"""Business state is Cloud DB only; no file or in-memory production fallback.

Candidates are immutable payload revisions with one terminal review decision.
A publication is a single atomic insert batch: manifest + frozen item records.
Each exact item revision can be frozen once. Withdrawal is one atomic conditional
update affecting the whole bounded batch. No cross-request transactions claimed.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .clouddb import Client, CloudDBError
from .collection_pipeline import publication_metrics
from .contracts.encoding import compact
from .contracts.intel_contract import digest, valid_url, validate_items
from .identity import Principal

SUMMARY_FIELDS = [
    "item_id",
    "title",
    "url",
    "org_or_author",
    "date",
    "domain",
    "source_type",
    "medium",
    "summary",
    "importance",
    "revision",
]
TABLE_CANDIDATES = "intel_candidates"
TABLE_FROZEN = "intel_frozen"
TABLE_RUNS = "intel_runs"
TABLE_SOURCES = "intel_sources"
MAX_ITEMS = 80


def timestamp():
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def eq(field, value):
    return {"field": field, "operator": "eq", "value": value}


def conjunction(*conditions):
    return {"logic": "and", "conditions": list(conditions)}


def bounded_text(value, name, maximum=200):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise HTTPException(422, name + "_invalid")
    return value.strip()


class IntelService:
    def __init__(self, database: Client):
        self.database = database

    @staticmethod
    def storage_ready():
        # Configuration presence only. Not a network/DDL or full readiness check.
        return bool(os.environ.get("DATABASE_URL"))

    def invoke(self, operation, *args):
        try:
            return operation(*args)
        except CloudDBError as error:
            if error.status_code == 409:
                raise HTTPException(
                    409, "unique_conflict_verify_existing_write"
                ) from None
            if not self.storage_ready():
                raise HTTPException(503, "storage_not_configured") from None
            raise HTTPException(503, "storage_unavailable") from None

    def query(self, table, body):
        return self.invoke(self.database.query, table, body)

    def lookup(self, table, principal, conditions):
        result = self.query(
            table,
            {"filters": [eq("tenant", principal.tenant), *conditions], "limit": 2},
        )
        return result.get("records", [None])[0] if result.get("records") else None

    @staticmethod
    def ensure_editor(principal):
        if principal.role != "admin":
            raise HTTPException(403, "administrator_required")

    def import_items(self, principal: Principal, body):
        self.ensure_editor(principal)
        run_id = bounded_text(body.get("run_id"), "run_id", 150)
        items = body.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
            raise HTTPException(422, "items_expected_1_to_80")
        if len(compact(body).encode()) > 800_000:
            raise HTTPException(413, "payload_too_large")
        try:
            items = validate_items(items)
        except (ValueError, TypeError, KeyError):
            raise HTTPException(422, "intel_item_contract_invalid") from None
        records = []
        for item in items:
            records.append(
                {
                    "tenant": principal.tenant,
                    "candidate_key": item["item_id"] + ":" + item["revision"],
                    "item_id": item["item_id"],
                    "revision": item["revision"],
                    "payload_hash": digest(item),
                    "title": item["title"],
                    "date": item["date"],
                    "domain": item["domain"],
                    "source_type": item["source_type"],
                    "medium": item["medium"],
                    "importance": item["importance"],
                    "summary": item["summary"],
                    "org_or_author": item["org_or_author"],
                    "url": item["url"],
                    "payload": item,
                    "payload_text": compact(item),
                    "status": "pending",
                    "review": None,
                    "run_id": run_id,
                    "created_by": principal.username,
                }
            )
        keys = [record["candidate_key"] for record in records]
        existing = self.query(
            TABLE_CANDIDATES,
            {
                "filters": [
                    eq("tenant", principal.tenant),
                    {"field": "candidate_key", "operator": "in", "value": keys},
                ],
                "limit": MAX_ITEMS,
            },
        )["records"]
        by_key = {record["candidate_key"]: record for record in existing}
        for record in records:
            existing_record = by_key.get(record["candidate_key"])
            if (
                existing_record
                and existing_record["payload_hash"] != record["payload_hash"]
            ):
                raise HTTPException(409, "same_revision_different_payload")
            if existing_record and not existing_record.get("payload_text"):
                # Explicit first-release compatibility recovery: exact original
                # hash + semantic equality, never a rewritten review or payload.
                if existing_record["payload"] != record["payload"]:
                    raise HTTPException(409, "existing_payload_semantics_mismatch")
                updated = self.invoke(
                    self.database.update_records,
                    TABLE_CANDIDATES,
                    {
                        "filter": conjunction(
                            eq("tenant", principal.tenant),
                            eq("_id", existing_record["_id"]),
                            eq("payload_hash", record["payload_hash"]),
                            {
                                "field": "payload_text",
                                "operator": "is_null",
                                "value": True,
                            },
                        ),
                        "data": {"payload_text": record["payload_text"]},
                        "limit": 1,
                    },
                )
                if int(updated.get("updated_count", 0)) != 1:
                    raise HTTPException(409, "payload_text_recovery_verify")
        fresh = [record for record in records if record["candidate_key"] not in by_key]
        if fresh:
            # Unknown outcomes and conflicts are never automatically replayed.
            created = self.invoke(
                self.database.insert_records, TABLE_CANDIDATES, {"records": fresh}
            )["records"]
            by_key.update({record["candidate_key"]: record for record in created})
        frozen_keys = self.frozen_references(principal, records)
        return {
            "imported": len(fresh),
            "duplicates": len(existing),
            "records": [
                {
                    "candidate_id": by_key[key]["_id"],
                    "item_id": by_key[key]["item_id"],
                    "revision": by_key[key]["revision"],
                    "payload_hash": by_key[key]["payload_hash"],
                    "status": by_key[key]["status"],
                    "frozen": (by_key[key]["item_id"], by_key[key]["revision"])
                    in frozen_keys,
                    "frozen_status": frozen_keys.get(
                        (by_key[key]["item_id"], by_key[key]["revision"]), {}
                    ).get("status"),
                    "publication_id": frozen_keys.get(
                        (by_key[key]["item_id"], by_key[key]["revision"]), {}
                    ).get("publication_id"),
                }
                for key in keys
            ],
        }

    def frozen_references(self, principal, records):
        if not records:
            return {}
        result = self.query(
            TABLE_FROZEN,
            {
                "filters": [
                    eq("tenant", principal.tenant),
                    eq("record_type", "item"),
                    {
                        "field": "entry_key",
                        "operator": "in",
                        "value": [
                            "item:" + r["item_id"] + ":" + r["revision"]
                            for r in records
                        ],
                    },
                ],
                "fields": ["item_id", "revision", "status", "publication_id"],
                "limit": MAX_ITEMS,
            },
        )
        if result["has_more"]:
            raise HTTPException(409, "frozen_history_requires_exact_review")
        return {(r["item_id"], r["revision"]): r for r in result["records"]}

    def candidates_page(self, principal, offset=0, limit=20):
        self.ensure_editor(principal)
        page = self.records_page(
            principal,
            TABLE_CANDIDATES,
            offset,
            limit,
            fields=[
                "_id",
                "item_id",
                "title",
                "date",
                "status",
                "revision",
                "payload_hash",
                "org_or_author",
                "importance",
            ],
        )
        frozen = self.frozen_references(principal, page["records"])
        for row in page["records"]:
            match = frozen.get((row["item_id"], row["revision"]))
            row["frozen"] = match is not None
            row["frozen_status"] = match["status"] if match else None
            row["publication_id"] = match["publication_id"] if match else None
            row["importance"] = int(row["importance"])
        page["total"] = int(page["total"])
        return page

    def source_health_page(self, principal, offset=0, limit=20):
        self.ensure_editor(principal)
        page = self.records_page(
            principal,
            TABLE_SOURCES,
            offset,
            limit,
            fields=[
                "source_id",
                "url",
                "name",
                "slice",
                "kind",
                "cadence",
                "enabled",
                "core_daily",
                "health",
                "checked_at",
            ],
        )
        recent = self.query(
            TABLE_RUNS,
            {
                "filters": [eq("tenant", principal.tenant), eq("record_type", "run")],
                "fields": ["run_id", "payload"],
                "sort": [{"field": "observed_at", "direction": "desc"}],
                "limit": 20,
            },
        )
        health = {}
        for report in recent["records"]:
            for source in report["payload"].get("source_runs", []):
                old = health.get(source["source_id"])
                if not old or datetime.fromisoformat(
                    source["checked_at"]
                ) > datetime.fromisoformat(old["checked_at"]):
                    health[source["source_id"]] = {**source, "run_id": report["run_id"]}
        for row in page["records"]:
            observed = health.get(row["source_id"])
            if observed:
                row.update(
                    health=observed["status"],
                    checked_at=observed["checked_at"],
                    last_run_id=observed["run_id"],
                )
            row["health_history_partial"] = recent["has_more"] and not observed
        page["total"] = int(page["total"])
        return page

    @staticmethod
    def preserved_payload(record):
        """JSONB reorders keys; verify original serialized bytes and semantics."""
        text = record.get("payload_text")
        if not isinstance(text, str) or not text:
            raise HTTPException(409, "preserved_payload_text_missing")
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != record["payload_hash"]:
            raise HTTPException(409, "stored_payload_bytes_mismatch")
        try:
            item = json.loads(text)
            if item != record["payload"]:
                raise ValueError()
            normalized = validate_items([item])[0]
            if (
                normalized["item_id"] != record["item_id"]
                or normalized["revision"] != record["revision"]
            ):
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            raise HTTPException(409, "stored_payload_semantics_mismatch") from None
        return item

    def candidate_detail(self, principal, candidate_id):
        self.ensure_editor(principal)
        candidate_id = bounded_text(candidate_id, "candidate_id", 100)
        record = self.lookup(TABLE_CANDIDATES, principal, [eq("_id", candidate_id)])
        if not record:
            raise HTTPException(404, "candidate_not_found")
        return {"candidate": record}

    def review(self, principal, body):
        self.ensure_editor(principal)
        candidate_id = bounded_text(body.get("candidate_id"), "candidate_id", 100)
        candidate = self.lookup(TABLE_CANDIDATES, principal, [eq("_id", candidate_id)])
        if not candidate:
            raise HTTPException(404, "candidate_not_found")
        revision, payload_hash = body.get("revision"), body.get("payload_hash")
        if (
            revision != candidate["revision"]
            or payload_hash != candidate["payload_hash"]
        ):
            raise HTTPException(409, "review_content_mismatch")
        decision = body.get("decision")
        if decision not in ("approved", "rejected"):
            raise HTTPException(422, "review_decision_invalid")
        comment = bounded_text(body.get("comment"), "review_comment", 2000)
        if candidate["status"] != "pending":
            if candidate["status"] == decision:
                return {
                    "candidate_id": candidate_id,
                    "decision": decision,
                    "revision": revision,
                }
            raise HTTPException(409, "review_terminal_immutable")
        if decision == "approved":
            self.validate_publishable(self.preserved_payload(candidate))
        review = {
            "decision": decision,
            "revision": revision,
            "payload_hash": payload_hash,
            "comment": comment,
            "reviewer": principal.username,
            "reviewed_at": timestamp(),
        }
        result = self.invoke(
            self.database.update_records,
            TABLE_CANDIDATES,
            {
                "filter": conjunction(
                    eq("tenant", principal.tenant),
                    eq("_id", candidate_id),
                    eq("revision", revision),
                    eq("payload_hash", payload_hash),
                    eq("status", "pending"),
                ),
                "data": {"status": decision, "review": review},
                "limit": 1,
            },
        )
        if int(result.get("updated_count", 0)) != 1:
            raise HTTPException(409, "review_concurrent_change_verify")
        return {
            "candidate_id": candidate_id,
            "decision": decision,
            "revision": revision,
        }

    def _update_where(self, table, body):
        return self.database.update_records(table, body)

    @staticmethod
    def validate_publishable(item):
        try:
            validate_items([item], publication=True)
        except (ValueError, TypeError, KeyError):
            raise HTTPException(422, "publication_contract_invalid") from None
        if (
            item.get("verification_status") != "verified"
            or item.get("importance", 0) < 4
        ):
            raise HTTPException(422, "verified_important_items_only")
        evidence = item.get("evidence", [])
        primary = {
            source["url"]
            for source in item.get("sources", [])
            if source.get("role") == "primary"
        }
        if (
            len(evidence) < 2
            or not primary
            or len({ev.get("quote") for ev in evidence}) < 2
        ):
            raise HTTPException(422, "two_distinct_primary_evidence_required")
        if not all(
            valid_url(ev.get("url")) and ev.get("quote") and ev.get("locator")
            for ev in evidence
        ):
            raise HTTPException(422, "evidence_invalid")
        if len({ev["quote"] for ev in evidence if ev["url"] in primary}) < 2:
            raise HTTPException(422, "two_distinct_primary_evidence_required")
        # The Agent/admin must actually verify quote continuity and attribution.
        # Strings and role labels alone do not prove factual verification.
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        day = datetime.fromisoformat(item["date"]).date()
        if not today - timedelta(days=2) <= day <= today:
            raise HTTPException(422, "item_outside_recent_window")
        if item.get("ranking") and not item.get("snapshot_at"):
            raise HTTPException(422, "ranking_snapshot_required")
        leaderboard = item.get("leaderboard", {})
        board_id = leaderboard.get("id")
        if board_id in ("github", "producthunt"):
            zone = "Asia/Shanghai" if board_id == "github" else "America/Los_Angeles"
            board_day = datetime.now(ZoneInfo(zone)).date().isoformat()
            if item["date"] != board_day or leaderboard.get("period") != board_day:
                raise HTTPException(422, "leaderboard_not_platform_today")
            if not item.get("ranking"):
                raise HTTPException(422, "leaderboard_ranks_required")

    def publish(self, principal, body):
        self.ensure_editor(principal)
        key = bounded_text(body.get("publication_key"), "publication_key", 150)
        title = bounded_text(body.get("title"), "title", 200)
        references = body.get("candidates")
        if not isinstance(references, list) or not 1 <= len(references) <= MAX_ITEMS:
            raise HTTPException(422, "candidates_expected_1_to_80")
        ids = [ref.get("candidate_id") for ref in references if isinstance(ref, dict)]
        if (
            len(ids) != len(references)
            or len(ids) != len(set(ids))
            or not all(isinstance(i, str) for i in ids)
        ):
            raise HTTPException(422, "candidate_references_invalid")
        result = self.query(
            TABLE_CANDIDATES,
            {
                "filters": [
                    eq("tenant", principal.tenant),
                    {"field": "_id", "operator": "in", "value": ids},
                ],
                "limit": MAX_ITEMS,
            },
        )["records"]
        by_id = {row["_id"]: row for row in result}
        frozen = []
        for ref in references:
            row = by_id.get(ref["candidate_id"])
            if not row:
                raise HTTPException(404, "candidate_not_found")
            if row["status"] != "approved" or not row.get("review"):
                raise HTTPException(409, "candidate_not_approved")
            if (
                ref.get("revision") != row["revision"]
                or ref.get("payload_hash") != row["payload_hash"]
            ):
                raise HTTPException(409, "freeze_content_mismatch")
            original = self.preserved_payload(row)
            if row["review"]["payload_hash"] != row["payload_hash"]:
                raise HTTPException(409, "stored_review_payload_mismatch")
            self.validate_publishable(original)
            row["payload"] = original
            frozen.append(row)
        if len({row["item_id"] for row in frozen}) != len(frozen):
            raise HTTPException(422, "only_one_revision_per_item_in_batch")
        manifest_hash = digest({"title": title, "references": references})
        publication_id = "batch_" + digest([principal.tenant, key])[:24]
        existing = self.lookup(
            TABLE_FROZEN, principal, [eq("entry_key", "manifest:" + key)]
        )
        if existing:
            if existing["payload_hash"] != manifest_hash:
                raise HTTPException(409, "idempotency_key_payload_changed")
            return {
                "publication_id": publication_id,
                "item_count": int(existing["item_count"]),
                "status": existing["status"],
                **self.batch_metrics(
                    principal, publication_id, int(existing["item_count"])
                ),
            }
        common = {
            "tenant": principal.tenant,
            "publication_id": publication_id,
            "publication_key": key,
            "publication_title": title,
            "published_at": timestamp(),
            "created_by": principal.username,
            "status": "published",
            "withdraw_reason": None,
        }
        records = [
            {
                **common,
                "entry_key": "manifest:" + key,
                "record_type": "manifest",
                "board_id": "",
                "item_id": "",
                "revision": "",
                "date": "",
                "domain": "",
                "source_type": "",
                "medium": "",
                "importance": 0,
                "title": title,
                "summary": "",
                "org_or_author": "",
                "url": "",
                "payload": {"references": references},
                "payload_text": compact({"title": title, "references": references}),
                "review": None,
                "payload_hash": manifest_hash,
                "item_count": len(frozen),
            }
        ]
        for row in frozen:
            records.append(
                {
                    **common,
                    **{f: row[f] for f in SUMMARY_FIELDS},
                    "entry_key": "item:" + row["item_id"] + ":" + row["revision"],
                    "record_type": "item",
                    "board_id": row["payload"].get("leaderboard", {}).get("id", ""),
                    "payload": row["payload"],
                    "payload_text": row["payload_text"],
                    "review": row["review"],
                    "payload_hash": row["payload_hash"],
                    "item_count": 0,
                }
            )
        if len(compact({"records": records}).encode()) > 800_000:
            raise HTTPException(413, "frozen_batch_too_large")
        self.invoke(self.database.insert_records, TABLE_FROZEN, {"records": records})
        return {
            "publication_id": publication_id,
            "item_count": len(frozen),
            "status": "published",
            **publication_metrics([row["payload"] for row in frozen]),
        }

    def batch_metrics(self, principal, publication_id, expected_count):
        """Bounded exact-batch accounting; board rows never count as articles."""
        result = self.query(
            TABLE_FROZEN,
            {
                "filters": [
                    eq("tenant", principal.tenant),
                    eq("publication_id", publication_id),
                    eq("record_type", "item"),
                ],
                "fields": [
                    "item_id",
                    "revision",
                    "board_id",
                    "domain",
                    "source_type",
                    "medium",
                ],
                "limit": MAX_ITEMS,
            },
        )
        if result.get("has_more") or int(result["total"]) != expected_count:
            raise HTTPException(409, "batch_metrics_incomplete_verify_readback")
        return publication_metrics(result["records"])

    def withdraw(self, principal, body):
        self.ensure_editor(principal)
        publication_id = bounded_text(body.get("publication_id"), "publication_id", 100)
        reason = bounded_text(body.get("reason"), "reason", 1000)
        manifest = self.lookup(
            TABLE_FROZEN,
            principal,
            [eq("publication_id", publication_id), eq("record_type", "manifest")],
        )
        if not manifest:
            raise HTTPException(404, "publication_not_found")
        if manifest["status"] == "published":
            result = self.invoke(
                self._update_where,
                TABLE_FROZEN,
                {
                    "filter": conjunction(
                        eq("tenant", principal.tenant),
                        eq("publication_id", publication_id),
                        eq("status", "published"),
                    ),
                    "data": {"status": "withdrawn", "withdraw_reason": reason},
                    "limit": MAX_ITEMS + 1,
                },
            )
            if int(result.get("updated_count", 0)) != int(manifest["item_count"]) + 1:
                raise HTTPException(409, "withdraw_count_mismatch_verify")
        return {
            "publication_id": publication_id,
            "item_count": int(manifest["item_count"]),
            "status": "withdrawn",
        }

    def library(
        self,
        principal,
        range="3d",
        slice="all",
        query="",
        offset=0,
        limit=20,
        view="all",
    ):
        conditions = [
            eq("tenant", principal.tenant),
            eq("record_type", "item"),
            eq("status", "published"),
        ]
        if view not in ("editorial", "all"):
            raise HTTPException(422, "library_view_invalid")
        if view == "editorial":
            # Keep board snapshots in storage and exact-revision readback, but not
            # in the news feed. Filter before counting, paging and choosing a lead.
            conditions.append(
                {
                    "logic": "or",
                    "conditions": [
                        eq("board_id", ""),
                        {"field": "board_id", "operator": "is_null", "value": True},
                    ],
                }
            )
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        if range not in ("3d", "7d", "all"):
            raise HTTPException(422, "range_invalid")
        if range != "all":
            conditions.append(
                {
                    "field": "date",
                    "operator": "gte",
                    "value": (today - timedelta(days=int(range[:-1]) - 1)).isoformat(),
                }
            )
        if slice in ("model", "agent", "hardware", "vc", "opinion"):
            conditions.append(eq("domain", slice))
        elif slice in ("paper", "benchmark"):
            conditions.append(eq("source_type", slice))
        elif slice == "media":
            conditions.append(
                {"field": "medium", "operator": "in", "value": ["video", "podcast"]}
            )
        elif slice != "all":
            raise HTTPException(422, "slice_invalid")
        if query.strip():
            conditions.append(
                {
                    "logic": "or",
                    "conditions": [
                        {
                            "field": "title",
                            "operator": "like",
                            "value": "%" + query.strip()[:100] + "%",
                        },
                        {
                            "field": "org_or_author",
                            "operator": "like",
                            "value": "%" + query.strip()[:100] + "%",
                        },
                    ],
                }
            )
        # Exact revision records are frozen; historical revisions may coexist and are explicit.
        result = self.query(
            TABLE_FROZEN,
            {
                "filter": conjunction(*conditions),
                "fields": SUMMARY_FIELDS + ["published_at"],
                "sort": [
                    {"field": "date", "direction": "desc"},
                    {"field": "importance", "direction": "desc"},
                ],
                "limit": max(1, min(limit, 50)),
                "offset": max(0, offset),
            },
        )
        for row in result["records"]:
            row["importance"] = int(row["importance"])
        latest = self.query(
            TABLE_FROZEN,
            {
                "filter": conjunction(*conditions),
                "fields": ["published_at"],
                "sort": [{"field": "published_at", "direction": "desc"}],
                "limit": 1,
            },
        )
        return {
            "items": result["records"],
            "total": int(result["total"]),
            "has_more": result["has_more"],
            "latest_published_at": latest["records"][0]["published_at"]
            if latest["records"]
            else "",
        }

    def detail(self, principal, item_id, revision=""):
        item_id = bounded_text(item_id, "item_id", 100)
        if revision and (not isinstance(revision, str) or len(revision) != 64):
            raise HTTPException(422, "revision_invalid")
        result = self.query(
            TABLE_FROZEN,
            {
                "filters": [
                    eq("tenant", principal.tenant),
                    eq("item_id", item_id),
                    eq("record_type", "item"),
                    eq("status", "published"),
                    *([eq("revision", revision)] if revision else []),
                ],
                "sort": [{"field": "published_at", "direction": "desc"}],
                "limit": 1,
            },
        )
        if not result["records"]:
            raise HTTPException(404, "published_item_not_found")
        row = result["records"][0]
        return {
            "item": self.preserved_payload(row),
            "publication": {
                k: row[k]
                for k in ["publication_id", "publication_title", "published_at"]
            },
        }

    def records_page(
        self, principal, table, offset=0, limit=20, conditions=None, fields=None
    ):
        result = self.query(
            table,
            {
                "filters": [eq("tenant", principal.tenant), *(conditions or [])],
                **({"fields": fields} if fields else {}),
                "limit": max(1, min(limit, 50)),
                "offset": max(0, offset),
            },
        )
        return {key: result[key] for key in ("records", "total", "has_more")}

    def register_sources(self, principal, sources):
        self.ensure_editor(principal)
        if not isinstance(sources, list) or not 1 <= len(sources) <= 100:
            raise HTTPException(422, "sources_expected_1_to_100")
        if len(compact(sources).encode()) > 250_000:
            raise HTTPException(413, "source_registry_too_large")
        records = []
        ids = set()
        for source in sources:
            if not isinstance(source, dict) or not valid_url(source.get("url")):
                raise HTTPException(422, "source_url_invalid")
            source_id = bounded_text(source.get("source_id"), "source_id", 80)
            if source_id in ids:
                raise HTTPException(422, "duplicate_source_id")
            ids.add(source_id)
            slices = source.get("slices")
            if (
                not isinstance(slices, list)
                or not slices
                or not all(
                    s
                    in (
                        "model",
                        "agent",
                        "hardware",
                        "vc",
                        "opinion",
                        "paper",
                        "benchmark",
                        "media",
                        "discovery",
                    )
                    for s in slices
                )
            ):
                raise HTTPException(422, "source_slices_invalid")
            if source.get("method") not in ("browser", "rss", "atom", "mcp"):
                raise HTTPException(422, "source_method_invalid")
            if (
                type(source.get("enabled")) is not bool
                or type(source.get("core_daily")) is not bool
            ):
                raise HTTPException(422, "source_activation_invalid")
            audit = source.get("audit", {})
            if not isinstance(audit, dict):
                raise HTTPException(422, "source_audit_invalid")
            records.append(
                {
                    "tenant": principal.tenant,
                    "source_id": source_id,
                    "url": source["url"],
                    "name": bounded_text(source.get("name"), "source_name", 200),
                    "slice": ",".join(slices),
                    "kind": source["method"],
                    "cadence": "daily",
                    "enabled": source["enabled"],
                    "core_daily": source["core_daily"],
                    "health": bounded_text(
                        source.get("health", "not_checked"), "source_health", 60
                    ),
                    "checked_at": None,
                    "audit": audit,
                }
            )
        self.invoke(
            self.database.upsert_records,
            TABLE_SOURCES,
            {
                "conflict_fields": ["tenant", "source_id"],
                "records": records,
                "update_fields": [
                    "url",
                    "name",
                    "slice",
                    "kind",
                    "cadence",
                    "enabled",
                    "core_daily",
                    "audit",
                ],
            },
        )
        return {
            "registered": len(records),
            "core_daily": sum(r["core_daily"] for r in records),
        }

    def record_run(self, principal, body):
        """Save a terminal collection report and compact board states atomically."""
        self.ensure_editor(principal)
        run_id = bounded_text(body.get("run_id"), "run_id", 150)
        payload = body.get("payload")
        if not isinstance(payload, dict) or len(compact(payload).encode()) > 100_000:
            raise HTTPException(422, "run_payload_invalid")
        status = payload.get("status")
        if status not in ("complete", "partial", "failed", "no_new_items"):
            raise HTTPException(422, "run_status_invalid")
        expected, runs = payload.get("expected_source_ids"), payload.get("source_runs")
        if (
            not isinstance(expected, list)
            or not isinstance(runs, list)
            or len(expected) > 200
        ):
            raise HTTPException(422, "source_coverage_required")
        if not all(isinstance(x, str) and x for x in expected) or len(expected) != len(
            set(expected)
        ):
            raise HTTPException(422, "expected_source_ids_invalid")
        seen = set()
        for run in runs:
            if (
                not isinstance(run, dict)
                or run.get("source_id") not in expected
                or run["source_id"] in seen
            ):
                raise HTTPException(422, "source_run_identity_invalid")
            seen.add(run["source_id"])
            if run.get("status") not in (
                "success_new",
                "success_empty",
                "restricted",
                "transient_failure",
                "invalid",
                "partial",
            ):
                raise HTTPException(422, "source_run_status_invalid")
            if not valid_url(run.get("url")):
                raise HTTPException(422, "source_run_url_invalid")
            try:
                checked = datetime.fromisoformat(run["checked_at"])
                if checked.tzinfo is None:
                    raise ValueError()
            except (ValueError, TypeError, KeyError):
                raise HTTPException(422, "source_run_time_invalid") from None
        all_success = len(seen) == len(expected) and all(
            r["status"] in ("success_new", "success_empty") for r in runs
        )
        if status in ("complete", "no_new_items") and not all_success:
            raise HTTPException(422, "incomplete_coverage_cannot_be_complete")
        payload_hash = digest(payload)
        existing = self.lookup(TABLE_RUNS, principal, [eq("run_id", run_id)])
        if existing:
            if existing["payload_hash"] != payload_hash:
                raise HTTPException(409, "run_id_payload_changed")
            return {"run_id": run_id, "status": status}
        base = {"tenant": principal.tenant, "created_by": principal.username}
        records = [
            {
                **base,
                "run_id": run_id,
                "record_type": "run",
                "status": status,
                "payload": payload,
                "payload_hash": payload_hash,
                "board_id": "",
                "date": "",
                "observed_at": timestamp(),
            }
        ]
        observations = payload.get("board_observations", [])
        if not isinstance(observations, list) or len(observations) > 2:
            raise HTTPException(422, "board_observations_invalid")
        boards_seen = set()
        for observation in observations:
            if not isinstance(observation, dict):
                raise HTTPException(422, "board_observation_invalid")
            name = observation.get("board_id")
            if name not in ("github", "producthunt") or name in boards_seen:
                raise HTTPException(422, "board_observation_identity_invalid")
            boards_seen.add(name)
            if observation.get("state") not in (
                "success_new",
                "success_empty",
                "scores_hidden",
                "ranking_unavailable",
                "partial",
                "restricted",
                "transient_failure",
                "invalid",
            ):
                raise HTTPException(422, "board_observation_state_invalid")
            try:
                observed_at = datetime.fromisoformat(observation["observed_at"])
                if observed_at.tzinfo is None:
                    raise ValueError()
                zone = ZoneInfo(
                    "Asia/Shanghai" if name == "github" else "America/Los_Angeles"
                )
                if (
                    observed_at.astimezone(zone).date().isoformat()
                    != observation["date"]
                ):
                    raise ValueError()
            except (KeyError, ValueError, TypeError):
                raise HTTPException(422, "board_observation_time_invalid") from None
            if (
                not valid_url(observation.get("source_url"))
                or type(observation.get("count")) is not int
                or not 0 <= observation["count"] <= 100
            ):
                raise HTTPException(422, "board_observation_fields_invalid")
            # No raw credentials or arbitrary diagnostic objects in the public status record.
            public = {
                k: observation[k]
                for k in (
                    "board_id",
                    "date",
                    "state",
                    "observed_at",
                    "source_url",
                    "count",
                )
            }
            records.append(
                {
                    **base,
                    "run_id": f"{run_id}:{name}",
                    "record_type": "board",
                    "board_id": name,
                    "date": public["date"],
                    "status": public["state"],
                    "observed_at": public["observed_at"],
                    "payload": public,
                    "payload_hash": digest(public),
                }
            )
        self.invoke(self.database.insert_records, TABLE_RUNS, {"records": records})
        return {"run_id": run_id, "status": status}

    def rankings(self, principal):
        output = {}
        for name, zone in [
            ("github", "Asia/Shanghai"),
            ("producthunt", "America/Los_Angeles"),
        ]:
            day = datetime.now(ZoneInfo(zone)).date().isoformat()
            result = self.query(
                TABLE_FROZEN,
                {
                    "filters": [
                        eq("tenant", principal.tenant),
                        eq("board_id", name),
                        eq("status", "published"),
                        eq("record_type", "item"),
                        eq("date", day),
                    ],
                    "fields": ["payload"],
                    "sort": [{"field": "published_at", "direction": "desc"}],
                    "limit": 1,
                },
            )
            item = next(
                (
                    r["payload"]
                    for r in result["records"]
                    if r["payload"].get("leaderboard", {}).get("id") == name
                ),
                None,
            )
            observation = None
            if item is None:
                latest = self.query(
                    TABLE_RUNS,
                    {
                        "filters": [
                            eq("tenant", principal.tenant),
                            eq("record_type", "board"),
                            eq("board_id", name),
                            eq("date", day),
                        ],
                        "fields": ["status", "observed_at", "payload"],
                        "sort": [{"field": "observed_at", "direction": "desc"}],
                        "limit": 1,
                    },
                )
                if latest["records"]:
                    observation = latest["records"][0]
            output[name] = {
                "state": "published"
                if item
                else (
                    observation["status"]
                    if observation and observation["status"] != "success_new"
                    else "not_published"
                ),
                "date": day,
                "timezone": zone,
                "item": item,
                "observation": observation["payload"] if observation else None,
            }
        return output


service = IntelService(Client())
