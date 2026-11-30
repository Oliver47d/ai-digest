"""Durable once-per-day editorial claim, fail-closed on overlap or ambiguity.

Uses existing intel_runs unique (tenant, run_id), no schema or resource changes.
No TTL takeover: interrupted claims need authoritative/manual reconciliation.
No collection, publication, message or background job is initiated by these tools.
"""

from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .contracts.intel_contract import digest

TABLE = "intel_runs"
TERMINAL = {"complete", "partial", "no_new_items", "failed", "unknown"}
ERRORS = {
    "authentication_failed",
    "collection_failed",
    "publication_failed",
    "verification_failed",
    "budget_exhausted",
    "interrupted",
    "unknown_write",
}


def condition(field, value):
    return {"field": field, "operator": "eq", "value": value}


def public(row):
    payload = row["payload"]
    return {
        "execution_key": row["run_id"],
        "day": row["date"],
        "state": row["status"],
        "execution_id": payload["execution_id"],
        "collection_run_id": payload.get("collection_run_id", ""),
        "publication_key": payload.get("publication_key", ""),
        "resume_automatically": False,
        "message_sent_by_tool": False,
    }


def begin(service, principal, day, execution_id):
    service.ensure_editor(principal)
    if day != datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat():
        raise HTTPException(422, "editorial_day_must_be_today")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{8,80}", execution_id):
        raise HTTPException(422, "execution_id_invalid")
    key = "daily-execution:" + day
    existing = service.lookup(TABLE, principal, [condition("run_id", key)])
    if existing:
        if existing["record_type"] != "editorial_execution":
            raise HTTPException(409, "editorial_execution_key_collision")
        return {
            **public(existing),
            "acquired": False,
            "reason": "already_claimed_no_overlap_or_replay",
        }
    payload = {
        "execution_id": execution_id,
        "day": day,
        "collection_run_id": "",
        "publication_key": "",
        "failure_code": "",
    }
    record = {
        "tenant": principal.tenant,
        "run_id": key,
        "record_type": "editorial_execution",
        "board_id": "",
        "date": day,
        "observed_at": datetime.now(ZoneInfo("UTC")).isoformat(),
        "status": "running",
        "payload": payload,
        "payload_hash": digest(payload),
        "created_by": principal.username,
    }
    try:
        saved = service.invoke(service.database.insert_record, TABLE, record)
    except HTTPException as error:
        if error.status_code != 409:
            # Unknown insert outcomes are not retried; status read settles scope.
            raise
        existing = service.lookup(TABLE, principal, [condition("run_id", key)])
        if not existing or existing["record_type"] != "editorial_execution":
            raise HTTPException(409, "editorial_claim_conflict_verify") from None
        return {
            **public(existing),
            "acquired": False,
            "reason": "concurrent_claim_winner_exists",
        }
    return {**public(saved), "acquired": True, "reason": "first_unique_day_claim"}


def finish(
    service,
    principal,
    execution_key,
    execution_id,
    outcome,
    collection_run_id="",
    publication_key="",
    failure_code="",
):
    service.ensure_editor(principal)
    if (
        not re.fullmatch(r"daily-execution:\d{4}-\d{2}-\d{2}", execution_key)
        or outcome not in TERMINAL
    ):
        raise HTTPException(422, "editorial_finish_scope_invalid")
    row = service.lookup(TABLE, principal, [condition("run_id", execution_key)])
    if not row or row["record_type"] != "editorial_execution":
        raise HTTPException(404, "editorial_execution_not_found")
    if (
        row["payload"]["execution_id"] != execution_id
        or row["created_by"] != principal.username
    ):
        raise HTTPException(409, "editorial_execution_owner_mismatch")
    if any(len(value) > 150 for value in (collection_run_id, publication_key)):
        raise HTTPException(422, "editorial_reference_too_long")
    requested = {
        "execution_id": execution_id,
        "day": row["date"],
        "collection_run_id": collection_run_id,
        "publication_key": publication_key,
        "failure_code": failure_code,
    }
    if row["status"] in TERMINAL:
        if row["status"] == outcome and row["payload"] == requested:
            return {**public(row), "changed": False}
        raise HTTPException(409, "editorial_terminal_result_immutable")
    if row["status"] != "running":
        raise HTTPException(409, "editorial_execution_not_running")
    if outcome in {"failed", "unknown"}:
        if failure_code not in ERRORS:
            raise HTTPException(422, "editorial_classified_error_required")
    else:
        if failure_code:
            raise HTTPException(422, "editorial_success_cannot_have_failure_code")
        report = service.lookup(
            TABLE,
            principal,
            [condition("run_id", collection_run_id), condition("record_type", "run")],
        )
        if not report:
            raise HTTPException(409, "editorial_terminal_collection_required")
        if report["status"] not in {"complete", "partial", "no_new_items"}:
            raise HTTPException(409, "editorial_successful_collection_required")
        if (
            datetime.fromisoformat(report["observed_at"])
            .astimezone(ZoneInfo("Asia/Shanghai"))
            .date()
            .isoformat()
            != row["date"]
        ):
            raise HTTPException(409, "editorial_collection_day_mismatch")
        if outcome == "complete" and report["status"] != "complete":
            raise HTTPException(
                409, "partial_or_empty_collection_cannot_finish_complete"
            )
        if outcome == "no_new_items" and (
            report["status"] != "no_new_items" or publication_key
        ):
            raise HTTPException(409, "no_new_items_requires_complete_empty_report")
        if outcome == "complete" and not publication_key:
            raise HTTPException(409, "editorial_published_batch_required")
        if publication_key:
            manifest = service.lookup(
                "intel_frozen",
                principal,
                [
                    condition("publication_key", publication_key),
                    condition("record_type", "manifest"),
                    condition("status", "published"),
                ],
            )
            if not manifest or int(manifest["item_count"]) < 1:
                raise HTTPException(409, "editorial_published_batch_required")
            if (
                datetime.fromisoformat(manifest["published_at"])
                .astimezone(ZoneInfo("Asia/Shanghai"))
                .date()
                .isoformat()
                != row["date"]
            ):
                raise HTTPException(409, "editorial_batch_day_mismatch")
    result = service.invoke(
        service.database.update_records,
        TABLE,
        {
            "filter": {
                "logic": "and",
                "conditions": [
                    condition("tenant", principal.tenant),
                    condition("run_id", execution_key),
                    condition("record_type", "editorial_execution"),
                    condition("status", "running"),
                    condition("payload_hash", row["payload_hash"]),
                ],
            },
            "data": {
                "status": outcome,
                "payload": requested,
                "payload_hash": digest(requested),
            },
            "limit": 1,
        },
    )
    if int(result.get("updated_count", 0)) != 1:
        raise HTTPException(409, "editorial_concurrent_finish_verify")
    return {**public({**row, "status": outcome, "payload": requested}), "changed": True}
