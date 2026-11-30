"""Bounded, read-only operational health; availability != editorial completeness.

No writes, auto-repair, timers or notifications. No credentials in output.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .editorial_execution import condition, public

RUN_FIELDS = [
    "run_id",
    "record_type",
    "date",
    "status",
    "observed_at",
    "payload",
    "payload_hash",
]


def inspect(service, principal):
    service.ensure_editor(principal)
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    day = now.date().isoformat()
    capabilities = service.invoke(service.database.capabilities)
    if (
        not isinstance(capabilities, dict)
        or capabilities.get("backend") != "postgresql"
    ):
        raise HTTPException(503, "storage_capabilities_unexpected")
    latest = service.query(
        "intel_runs",
        {
            "filters": [
                condition("tenant", principal.tenant),
                condition("record_type", "run"),
            ],
            "fields": RUN_FIELDS,
            "sort": [{"field": "observed_at", "direction": "desc"}],
            "limit": 1,
        },
    )
    sources = service.query(
        "intel_sources",
        {
            "filters": [
                condition("tenant", principal.tenant),
                condition("enabled", True),
                condition("core_daily", True),
            ],
            "fields": ["source_id"],
            "limit": 1,
        },
    )
    frozen = service.query(
        "intel_frozen",
        {
            "filters": [
                condition("tenant", principal.tenant),
                condition("record_type", "item"),
                condition("status", "published"),
            ],
            "fields": ["item_id", "revision", "published_at"],
            "sort": [{"field": "published_at", "direction": "desc"}],
            "limit": 1,
        },
    )
    outstanding = service.query(
        "intel_candidates",
        {
            "filters": [
                condition("tenant", principal.tenant),
                condition("status", "pending"),
            ],
            "fields": ["item_id"],
            "limit": 1,
        },
    )
    day_records = service.query(
        "intel_runs",
        {
            "filters": [
                condition("tenant", principal.tenant),
                {
                    "field": "run_id",
                    "operator": "in",
                    "value": ["daily-execution:" + day, "notify:" + day],
                },
            ],
            "fields": RUN_FIELDS,
            "limit": 2,
        },
    )
    by_type = {r["record_type"]: r for r in day_records["records"]}
    warnings = []
    row = next(iter(latest["records"]), None)
    coverage = None
    if row:
        report = row["payload"]
        expected = report.get("expected_source_ids", [])
        runs = report.get("source_runs", [])
        checked = {r["source_id"] for r in runs}
        age = max(
            0,
            int(
                (
                    now
                    - datetime.fromisoformat(row["observed_at"]).astimezone(now.tzinfo)
                ).total_seconds()
            ),
        )
        coverage = {
            "run_id": row["run_id"],
            "state": row["status"],
            "observed_at": row["observed_at"],
            "age_seconds": age,
            "expected": len(expected),
            "checked": len(checked),
            "missing": len(set(expected) - checked),
            "status_counts": dict(Counter(r["status"] for r in runs)),
            "read_scope": report.get(
                "scope", "source tasks; not full article verification"
            ),
            "articles_verified_by_tool": False,
        }
        if row["status"] != "complete" and row["status"] != "no_new_items":
            warnings.append("latest_collection_" + row["status"])
        if age > 36 * 3600:
            warnings.append("latest_collection_older_than_36h")
        if coverage["expected"] != int(sources["total"]):
            warnings.append("latest_report_not_current_source_count")
    else:
        warnings.append("no_terminal_collection")
    execution = by_type.get("editorial_execution")
    notice = by_type.get("notification")
    if not execution:
        warnings.append("no_daily_execution_record_today")
    elif execution["status"] in {"running", "unknown", "failed"}:
        warnings.append("daily_execution_" + execution["status"])
    if not notice:
        warnings.append("no_self_notification_record_today")
    elif notice["status"] in {"reserved", "unknown", "failed"}:
        warnings.append("self_notification_" + notice["status"])
    limits = capabilities.get("limits", {})
    output = {
        "checked_at": now.isoformat(),
        "state": "attention_required" if warnings else "healthy",
        "storage": {
            "reachable": True,
            "backend": "postgresql",
            "api_version": capabilities.get("api_version"),
            "configured_capacity_bytes": limits.get("max_storage_bytes"),
            "physical_used_bytes": None,
            "cost_limit_configured": False,
            "note": "Capacity is dynamic capability, not actual use or billing; physical use and spend require control-plane review.",
        },
        "current_core_sources": int(sources["total"]),
        "published_revisions": int(frozen["total"]),
        "latest_published_at": frozen["records"][0]["published_at"]
        if frozen["records"]
        else None,
        "pending_candidates": int(outstanding["total"]),
        "latest_collection": coverage,
        "daily_execution": public(execution) if execution else None,
        "self_notification": {
            "state": notice["status"],
            "receipt_confirmed": notice["status"] == "sent"
            and bool(notice["payload"].get("receipt_id")),
            "send_allowed": False,
        }
        if notice
        else None,
        "warnings": warnings,
        "auto_repair": False,
        "message_sent": False,
        "independent_monitor_job": False,
    }
    return output
