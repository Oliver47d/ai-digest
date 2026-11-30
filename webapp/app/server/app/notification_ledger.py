"""Persistent, fail-closed self-notification ledger using the existing run table.

This service never sends a message. A single reservation per Shanghai day is
unique in Cloud DB. Unknown delivery is not automatically retried.
"""

from __future__ import annotations

import os
import re
from urllib.parse import urlsplit
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .contracts.intel_contract import digest

def site_url():
    site = os.environ.get("INTEL_SITE_URL", "")
    parsed = urlsplit(site)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(503, "notification_site_not_configured")
    return site

TABLE = "intel_runs"
REASONS = {
    "authentication_failed": "身份认证不可用",
    "collection_failed": "本轮采编未完成",
    "publication_failed": "发布未完成",
    "verification_failed": "发布结果未核对通过",
    "no_eligible_items": "本轮没有合格新增",
}


def reserve(service, principal, day, outcome, publication_id="", reason=""):
    service.ensure_editor(principal)
    site = site_url()
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    if day != today or outcome not in ("updated", "partial", "failed"):
        raise HTTPException(422, "notification_day_or_outcome_invalid")
    if outcome in ("updated", "partial"):
        manifest = service.lookup(
            "intel_frozen",
            principal,
            [
                {"field": "publication_id", "operator": "eq", "value": publication_id},
                {"field": "record_type", "operator": "eq", "value": "manifest"},
                {"field": "status", "operator": "eq", "value": "published"},
            ],
        )
        if not manifest or int(manifest["item_count"]) < 1:
            raise HTTPException(409, "notification_requires_published_batch")
        if (
            datetime.fromisoformat(manifest["published_at"])
            .astimezone(ZoneInfo("Asia/Shanghai"))
            .date()
            .isoformat()
            != day
        ):
            raise HTTPException(409, "notification_requires_today_publication")
        message = (
            f"AI情报站 {day} 已更新"
            + ("，部分来源待补" if outcome == "partial" else "")
            + f"，请登录查看：{site}"
        )
    else:
        if reason not in REASONS:
            raise HTTPException(422, "notification_failure_reason_required")
        message = f"AI情报站今日未更新，原因：{REASONS[reason]}，请查看：{site}"
    payload = {
        "day": day,
        "outcome": outcome,
        "publication_id": publication_id,
        "reason": reason,
        "message": message,
        "channel": "lark-user-self",
    }
    key = "notify:" + day
    existing = service.lookup(
        TABLE, principal, [{"field": "run_id", "operator": "eq", "value": key}]
    )
    if existing:
        # Never reinterpret a reservation as a successful send or reopen it.
        return {
            "notification_key": key,
            "state": existing["status"],
            "send_allowed": False,
            "message": existing["payload"]["message"],
            "idempotency_key": "ai-intel-" + day,
            "reason": "existing_reservation_verify_delivery_no_resend",
        }
    # Atomic unique index resolves simultaneous reservations. A conflict is not permission to send.
    service.invoke(
        service.database.insert_record,
        TABLE,
        {
            "tenant": principal.tenant,
            "run_id": key,
            "record_type": "notification",
            "board_id": "",
            "date": day,
            "observed_at": datetime.now(ZoneInfo("UTC")).isoformat(),
            "status": "reserved",
            "payload": payload,
            "payload_hash": digest(payload),
            "created_by": principal.username,
        },
    )
    return {
        "notification_key": key,
        "state": "reserved",
        "send_allowed": True,
        "message": message,
        "idempotency_key": "ai-intel-" + day,
    }


def confirm(service, principal, notification_key, state, receipt_id="", error_code=""):
    service.ensure_editor(principal)
    if not re.fullmatch(r"notify:\d{4}-\d{2}-\d{2}", notification_key) or state not in (
        "sent",
        "failed",
        "unknown",
    ):
        raise HTTPException(422, "notification_confirmation_invalid")
    if state == "sent" and not re.fullmatch(r"om_[A-Za-z0-9]+", receipt_id):
        raise HTTPException(422, "confirmed_send_receipt_required")
    if state != "sent" and (
        not re.fullmatch(r"[a-z0-9_-]{1,80}", error_code) or receipt_id
    ):
        raise HTTPException(422, "classified_notification_error_required")
    row = service.lookup(
        TABLE,
        principal,
        [{"field": "run_id", "operator": "eq", "value": notification_key}],
    )
    if not row or row["record_type"] != "notification":
        raise HTTPException(404, "notification_reservation_not_found")
    if row["status"] == "sent":
        if state != "sent" or row["payload"].get("receipt_id") != receipt_id:
            raise HTTPException(409, "confirmed_notification_immutable")
        return {
            "notification_key": notification_key,
            "state": "sent",
            "send_allowed": False,
        }
    if row["status"] == "failed":
        if state != "failed" or row["payload"].get("error_code") != error_code:
            raise HTTPException(
                409, "failed_notification_requires_manual_reconciliation"
            )
        return {
            "notification_key": notification_key,
            "state": "failed",
            "send_allowed": False,
        }
    # Unknown may be reconciled to sent only after fetching the real receipt.
    if row["status"] == "unknown" and state != "sent":
        if state == "unknown" and row["payload"].get("error_code") == error_code:
            return {
                "notification_key": notification_key,
                "state": "unknown",
                "send_allowed": False,
            }
        raise HTTPException(409, "unknown_notification_requires_receipt_reconciliation")
    payload = {**row["payload"], "receipt_id": receipt_id, "error_code": error_code}
    result = service.invoke(
        service.database.update_records,
        TABLE,
        {
            "filter": {
                "logic": "and",
                "conditions": [
                    {"field": "tenant", "operator": "eq", "value": principal.tenant},
                    {"field": "run_id", "operator": "eq", "value": notification_key},
                    {"field": "status", "operator": "eq", "value": row["status"]},
                ],
            },
            "data": {
                "status": state,
                "payload": payload,
                "payload_hash": digest(payload),
            },
            "limit": 1,
        },
    )
    if int(result.get("updated_count", 0)) != 1:
        raise HTTPException(409, "notification_concurrent_change_verify")
    return {"notification_key": notification_key, "state": state, "send_allowed": False}


def status(service, principal, run_id="", publication_key="", day=""):
    service.ensure_editor(principal)
    if not (run_id or publication_key or day) or any(
        len(x) > 150 for x in (run_id, publication_key, day)
    ):
        raise HTTPException(422, "editorial_status_scope_required")
    output = {}
    if run_id:
        row = service.lookup(
            TABLE,
            principal,
            [
                {"field": "run_id", "operator": "eq", "value": run_id},
                {"field": "record_type", "operator": "eq", "value": "run"},
            ],
        )
        output["collection"] = (
            None
            if not row
            else {
                "run_id": run_id,
                "status": row["status"],
                "expected_source_count": len(
                    row["payload"].get("expected_source_ids", [])
                ),
                "checked_source_count": len(row["payload"].get("source_runs", [])),
                "source_runs": row["payload"].get("source_runs", []),
                "board_observations": row["payload"].get("board_observations", []),
            }
        )
    if publication_key:
        row = service.lookup(
            "intel_frozen",
            principal,
            [
                {
                    "field": "publication_key",
                    "operator": "eq",
                    "value": publication_key,
                },
                {"field": "record_type", "operator": "eq", "value": "manifest"},
            ],
        )
        output["publication"] = (
            None
            if not row
            else {
                k: row[k]
                for k in ("publication_id", "status", "published_at", "item_count")
            }
        )
        if output["publication"]:
            output["publication"]["item_count"] = int(
                output["publication"]["item_count"]
            )
            output["publication"].update(
                service.batch_metrics(
                    principal, row["publication_id"], int(row["item_count"])
                )
            )
    if day:
        try:
            if datetime.fromisoformat(day).date().isoformat() != day:
                raise ValueError()
        except (ValueError, TypeError):
            raise HTTPException(422, "notification_day_invalid") from None
        row = service.lookup(
            TABLE,
            principal,
            [
                {"field": "run_id", "operator": "eq", "value": "notify:" + day},
                {"field": "record_type", "operator": "eq", "value": "notification"},
            ],
        )
        execution = service.lookup(
            TABLE,
            principal,
            [
                {
                    "field": "run_id",
                    "operator": "eq",
                    "value": "daily-execution:" + day,
                },
                {
                    "field": "record_type",
                    "operator": "eq",
                    "value": "editorial_execution",
                },
            ],
        )
        if execution:
            from .editorial_execution import public

            output["editorial_execution"] = public(execution)
        else:
            output["editorial_execution"] = None
        output["notification"] = (
            None
            if not row
            else {
                "notification_key": row["run_id"],
                "state": row["status"],
                "receipt_confirmed": row["status"] == "sent"
                and bool(row["payload"].get("receipt_id")),
                "send_allowed": False,
            }
        )
    return output
