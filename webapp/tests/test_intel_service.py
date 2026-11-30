"""Offline business tests: fake typed Cloud DB, no accounts or remote writes."""

from __future__ import annotations

import base64
import copy
import json
import sys
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app/server"))
from app.clouddb import CloudDBError
from app.contracts.intel_contract import normalize
from app.identity import Principal, principal_from_headers
from app.intel_service import TABLE_CANDIDATES, TABLE_FROZEN, IntelService
from fastapi import HTTPException


def matches(record, condition):
    if "conditions" in condition:
        results = [matches(record, child) for child in condition["conditions"]]
        return all(results) if condition["logic"] == "and" else any(results)
    value = record.get(condition["field"])
    expected = condition.get("value")
    op = condition["operator"]
    if op == "eq":
        return value == expected
    if op == "in":
        return value in expected
    if op == "gte":
        return value >= expected
    if op == "is_null":
        return (value is None) == expected
    if op == "like":
        return expected.strip("%").lower() in str(value).lower()
    raise AssertionError(op)


class FakeDB:
    def __init__(self):
        self.tables = {}
        self.calls = []
        self.counter = 0
        self.fail_next = False

    def query(self, table, body):
        self.calls.append(("query", table))
        rows = copy.deepcopy(self.tables.get(table, []))
        conditions = body.get("filters", [])
        if body.get("filter"):
            conditions.append(body["filter"])
        rows = [r for r in rows if all(matches(r, c) for c in conditions)]
        for sort in reversed(body.get("sort", [])):
            rows.sort(
                key=lambda r: r.get(sort["field"], ""),
                reverse=sort["direction"] == "desc",
            )
        total = len(rows)
        offset = body.get("offset", 0)
        limit = body.get("limit", 20)
        rows = rows[offset : offset + limit]
        if "fields" in body:
            rows = [{key: r[key] for key in body["fields"] if key in r} for r in rows]
        return {"records": rows, "total": total, "has_more": offset + limit < total}

    def insert_records(self, table, body):
        self.calls.append(("insert_batch", table))
        if self.fail_next:
            self.fail_next = False
            raise CloudDBError("offline simulated failure", status_code=503)
        records = copy.deepcopy(body["records"])
        existing = self.tables.get(table, [])
        for key in ["candidate_key", "entry_key"]:
            values = [r[key] for r in existing + records if key in r]
            if len(values) != len(set(values)):
                raise CloudDBError("unique conflict", status_code=409)
        for r in records:
            self.counter += 1
            r["_id"] = f"fake-{self.counter}"
            r["create_time"] = "2026-11-26T00:00:00Z"
        self.tables.setdefault(table, []).extend(records)
        return {"records": copy.deepcopy(records), "inserted_count": len(records)}

    def insert_record(self, table, body):
        return self.insert_records(table, {"records": [body]})["records"][0]

    def upsert_records(self, table, body):
        records = []
        for value in body["records"]:
            existing = next(
                (
                    r
                    for r in self.tables.get(table, [])
                    if all(r[k] == value[k] for k in body["conflict_fields"])
                ),
                None,
            )
            if existing:
                for field in body["update_fields"]:
                    existing[field] = copy.deepcopy(value[field])
                records.append(copy.deepcopy(existing))
            else:
                records.append(self.insert_record(table, value))
        return {"records": records, "upserted_count": len(records)}

    def update_records(self, table, body):
        self.calls.append(("conditional_update", table))
        count = 0
        for row in self.tables.get(table, []):
            if count < body["limit"] and matches(row, body["filter"]):
                row.update(copy.deepcopy(body["data"]))
                count += 1
        return {"updated_count": count}


def fixture(url="https://example.com/new-release"):
    return {
        "title": "Isolated test fixture",
        "url": url,
        "org_or_author": "Test fixture",
        "date": datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat(),
        "domain": "model",
        "source_type": "release",
        "medium": "text",
        "source_language": "en",
        "summary": "仅用于离线测试，不是真实情报。",
        "key_points": ["Fixture point one", "Fixture point two"],
        "why_it_matters": "Offline only.",
        "importance": 4,
        "sources": [{"url": url, "language": "en", "role": "primary"}],
        "evidence": [
            {"url": url, "quote": "Fixture sentence one.", "locator": "fixture 1"},
            {"url": url, "quote": "Fixture sentence two.", "locator": "fixture 2"},
        ],
        "verification_status": "verified",
    }


class BusinessTests(unittest.TestCase):
    def setUp(self):
        self.db = FakeDB()
        self.service = IntelService(self.db)
        self.p = Principal("editor.fixture", "admin")

    def imported(self, items=None):
        return self.service.import_items(
            self.p, {"run_id": "test-run", "items": items or [fixture()]}
        )["records"]

    def approved(self):
        ref = self.imported()[0]
        self.service.review(
            self.p, {**ref, "decision": "approved", "comment": "Offline fixture only"}
        )
        return ref

    def assert_status(self, status, fn):
        with self.assertRaises(HTTPException) as context:
            fn()
        self.assertEqual(context.exception.status_code, status)

    def test_missing_identity(self):
        self.assert_status(401, lambda: principal_from_headers({}))

    def test_invalid_identity(self):
        self.assert_status(401, lambda: principal_from_headers({"x-jwt-token": "bad"}))

    def test_unknown_member(self):
        from unittest.mock import patch
        with patch("app.identity._verified_claims", return_value={"sub": "stranger"}):
            self.assert_status(403, lambda: principal_from_headers({"authorization": "Bearer offline"}))

    def test_expired_identity(self):
        from unittest.mock import patch
        with patch("app.identity._verified_claims", side_effect=HTTPException(401, "expired")):
            self.assert_status(401, lambda: principal_from_headers({"authorization": "Bearer offline"}))

    def test_import_idempotent(self):
        first = self.imported()
        second = self.imported()
        self.assertEqual(first, second)
        self.assertEqual(len(self.db.tables[TABLE_CANDIDATES]), 1)

    def test_no_draft_visible(self):
        self.imported()
        self.assertEqual(self.service.library(self.p)["total"], 0)

    def test_same_revision_changed_status_fails_before_insert(self):
        self.imported()
        changed = fixture()
        changed["verification_status"] = "unverified"
        self.assert_status(
            409,
            lambda: self.service.import_items(
                self.p,
                {
                    "run_id": "x",
                    "items": [changed, fixture("https://example.com/other")],
                },
            ),
        )
        self.assertEqual(len(self.db.tables[TABLE_CANDIDATES]), 1)

    def test_invalid_enum(self):
        item = fixture()
        item["source_type"] = "article"
        self.assert_status(422, lambda: self.imported([item]))

    def test_review_mismatch(self):
        ref = self.imported()[0]
        self.assert_status(
            409,
            lambda: self.service.review(
                self.p,
                {**ref, "revision": "bad", "decision": "approved", "comment": "x"},
            ),
        )

    def test_primary_quotes_required(self):
        item = fixture()
        item["evidence"] = item["evidence"][:1]
        ref = self.imported([item])[0]
        self.assert_status(
            422,
            lambda: self.service.review(
                self.p, {**ref, "decision": "approved", "comment": "x"}
            ),
        )

    def test_terminal_review(self):
        ref = self.approved()
        self.assert_status(
            409,
            lambda: self.service.review(
                self.p, {**ref, "decision": "rejected", "comment": "x"}
            ),
        )

    def test_publish_requires_approved(self):
        ref = self.imported()[0]
        self.assert_status(
            409,
            lambda: self.service.publish(
                self.p, {"title": "test", "publication_key": "k", "candidates": [ref]}
            ),
        )

    def test_atomic_freeze_and_read(self):
        ref = self.approved()
        result = self.service.publish(
            self.p, {"title": "test", "publication_key": "k", "candidates": [ref]}
        )
        self.assertEqual(result["item_count"], 1)
        self.assertEqual(result["article_count"], 1)
        self.assertEqual(result["board_snapshot_count"], 0)
        self.assertEqual(result["articles_by_slice"]["model"], 1)
        self.assertEqual(len(self.db.tables[TABLE_FROZEN]), 2)
        self.assertEqual(self.service.library(self.p)["total"], 1)

    def test_batch_metrics_counts_only_exact_batch_versions(self):
        self.db.tables[TABLE_FROZEN] = [
            {
                "tenant": self.p.tenant,
                "publication_id": "batch-fixture",
                "record_type": "item",
                "item_id": "article",
                "revision": "v1",
                "board_id": "",
                "domain": "vc",
                "source_type": "news",
                "medium": "text",
            },
            {
                "tenant": self.p.tenant,
                "publication_id": "batch-fixture",
                "record_type": "item",
                "item_id": "board",
                "revision": "v1",
                "board_id": "github",
                "domain": "agent",
                "source_type": "benchmark",
                "medium": "text",
            },
            {
                "tenant": "other",
                "publication_id": "batch-fixture",
                "record_type": "item",
                "item_id": "hidden",
                "revision": "v1",
                "board_id": "",
                "domain": "vc",
                "source_type": "news",
                "medium": "text",
            },
        ]
        result = self.service.batch_metrics(self.p, "batch-fixture", 2)
        self.assertEqual(result["article_count"], 1)
        self.assertEqual(result["board_snapshot_count"], 1)
        self.assertEqual(result["articles_by_slice"]["agent"], 0)
        self.assertEqual(result["articles_by_slice"]["vc"], 1)
        self.assert_status(
            409, lambda: self.service.batch_metrics(self.p, "batch-fixture", 3)
        )

    def test_publish_idempotent(self):
        ref = self.approved()
        body = {"title": "test", "publication_key": "k", "candidates": [ref]}
        first = self.service.publish(self.p, body)
        second = self.service.publish(self.p, body)
        self.assertEqual(first, second)
        self.assertEqual(len(self.db.tables[TABLE_FROZEN]), 2)

    def test_publication_key_change_rejected(self):
        ref = self.approved()
        body = {"title": "test", "publication_key": "k", "candidates": [ref]}
        self.service.publish(self.p, body)
        self.assert_status(
            409, lambda: self.service.publish(self.p, {**body, "title": "changed"})
        )

    def test_atomic_failure_has_no_readable_half_batch(self):
        ref = self.approved()
        self.db.fail_next = True
        self.assert_status(
            503,
            lambda: self.service.publish(
                self.p, {"title": "test", "publication_key": "k", "candidates": [ref]}
            ),
        )
        self.assertEqual(self.service.library(self.p)["total"], 0)

    def test_whole_batch_withdraw(self):
        ref = self.approved()
        result = self.service.publish(
            self.p, {"title": "test", "publication_key": "k", "candidates": [ref]}
        )
        self.service.withdraw(
            self.p,
            {"publication_id": result["publication_id"], "reason": "Offline cleanup"},
        )
        self.assertTrue(
            all(row["status"] == "withdrawn" for row in self.db.tables[TABLE_FROZEN])
        )
        self.assertEqual(self.service.library(self.p)["total"], 0)

    def test_other_tenant_cannot_read(self):
        ref = self.approved()
        self.service.publish(
            self.p, {"title": "test", "publication_key": "k", "candidates": [ref]}
        )
        self.assertEqual(
            self.service.library(Principal("editor.fixture", "admin", "other"))["total"], 0
        )

    def test_reader_cannot_write_before_database_access(self):
        reader = Principal("reader.fixture", "reader")
        for name in ("import_items", "review", "publish", "withdraw", "record_run"):
            with self.subTest(name=name):
                self.assert_status(
                    403, lambda name=name: getattr(self.service, name)(reader, {})
                )
        self.assertEqual(self.db.calls, [])

    def test_reader_can_read_only_published(self):
        reader = Principal("reader.fixture", "reader")
        self.assertEqual(self.service.library(reader)["total"], 0)
        ref = self.approved()
        self.service.publish(
            self.p, {"title": "test", "publication_key": "r", "candidates": [ref]}
        )
        self.assertEqual(self.service.library(reader)["total"], 1)

    def test_detail_uses_exact_frozen_revision(self):
        first_item = fixture()
        first = self.imported([first_item])[0]
        self.service.review(
            self.p, {**first, "decision": "approved", "comment": "fixture"}
        )
        self.service.publish(
            self.p,
            {"title": "first", "publication_key": "first", "candidates": [first]},
        )
        second_item = {**fixture(), "summary": "Second isolated revision."}
        second = self.imported([second_item])[0]
        self.service.review(
            self.p, {**second, "decision": "approved", "comment": "fixture"}
        )
        self.service.publish(
            self.p,
            {"title": "second", "publication_key": "second", "candidates": [second]},
        )
        detail = self.service.detail(self.p, first["item_id"], first["revision"])
        self.assertEqual(detail["item"]["summary"], first_item["summary"])
        self.assertEqual(detail["publication"]["publication_title"], "first")
        self.assert_status(
            404, lambda: self.service.detail(self.p, first["item_id"], "f" * 64)
        )

    def test_second_quote_must_also_be_primary(self):
        item = fixture()
        item["evidence"][1]["url"] = "https://example.com/secondary"
        ref = self.imported([item])[0]
        self.assert_status(
            422,
            lambda: self.service.review(
                self.p, {**ref, "decision": "approved", "comment": "fixture"}
            ),
        )

    def test_review_conditional_failure_not_success(self):
        ref = self.imported()[0]
        self.db.update_records = lambda *args: {"updated_count": 0}
        self.assert_status(
            409,
            lambda: self.service.review(
                self.p, {**ref, "decision": "approved", "comment": "fixture"}
            ),
        )

    def test_rankings_filter_exact_board_before_limit(self):
        day = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        rows = [
            {
                "tenant": self.p.tenant,
                "board_id": "other",
                "record_type": "item",
                "status": "published",
                "date": day,
                "published_at": f"2026-11-26T10:{i:02}:00Z",
                "payload": {"leaderboard": {"id": "other"}},
            }
            for i in range(20)
        ]
        rows.append(
            {
                "tenant": self.p.tenant,
                "board_id": "github",
                "record_type": "item",
                "status": "published",
                "date": day,
                "published_at": "2026-11-26T00:00:00Z",
                "payload": {"leaderboard": {"id": "github"}, "ranking": [{"rank": 1}]},
            }
        )
        self.db.tables[TABLE_FROZEN] = rows
        result = self.service.rankings(self.p)
        self.assertEqual(result["github"]["state"], "published")

    def test_run_incomplete_cannot_claim_complete(self):
        self.assert_status(
            422,
            lambda: self.service.record_run(
                self.p,
                {
                    "run_id": "coverage",
                    "payload": {
                        "status": "complete",
                        "expected_source_ids": ["missing"],
                        "source_runs": [],
                    },
                },
            ),
        )

    def test_hidden_board_state_is_not_published(self):
        observed = datetime.now(ZoneInfo("America/Los_Angeles")).isoformat()
        day = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
        payload = {
            "status": "complete",
            "expected_source_ids": ["ph"],
            "source_runs": [
                {
                    "source_id": "ph",
                    "url": "https://mcp.producthunt.com/mcp",
                    "status": "success_new",
                    "checked_at": observed,
                }
            ],
            "board_observations": [
                {
                    "board_id": "producthunt",
                    "date": day,
                    "state": "scores_hidden",
                    "observed_at": observed,
                    "source_url": "https://mcp.producthunt.com/mcp",
                    "count": 38,
                }
            ],
        }
        first = self.service.record_run(
            self.p, {"run_id": "ph-status", "payload": payload}
        )
        second = self.service.record_run(
            self.p, {"run_id": "ph-status", "payload": payload}
        )
        self.assertEqual(first, second)
        board = self.service.rankings(self.p)["producthunt"]
        self.assertEqual(board["state"], "scores_hidden")
        self.assertIsNone(board["item"])

    def test_jsonb_key_reordering_preserves_review_and_detail(self):
        ref = self.approved()
        row = self.db.tables[TABLE_CANDIDATES][0]
        row["payload"] = json.loads(json.dumps(row["payload"], sort_keys=True))
        self.service.publish(
            self.p, {"title": "jsonb", "publication_key": "jsonb", "candidates": [ref]}
        )
        detail = self.service.detail(self.p, ref["item_id"], ref["revision"])
        self.assertEqual(detail["item"]["revision"], ref["revision"])

    def test_jsonb_content_tampering_cannot_publish(self):
        ref = self.approved()
        self.db.tables[TABLE_CANDIDATES][0]["payload"]["summary"] = "changed"
        self.assert_status(
            409,
            lambda: self.service.publish(
                self.p,
                {"title": "tamper", "publication_key": "tamper", "candidates": [ref]},
            ),
        )

    def test_missing_preserved_text_recovered_only_from_original_identical_input(self):
        ref = self.approved()
        row = self.db.tables[TABLE_CANDIDATES][0]
        row["payload_text"] = None
        row["payload"] = json.loads(json.dumps(row["payload"], sort_keys=True))
        self.assert_status(
            409,
            lambda: self.service.publish(
                self.p,
                {"title": "missing", "publication_key": "missing", "candidates": [ref]},
            ),
        )
        imported = self.imported()[0]
        self.assertEqual(imported["status"], "approved")
        self.assertEqual(imported["revision"], ref["revision"])
        self.service.publish(
            self.p,
            {"title": "restored", "publication_key": "restored", "candidates": [ref]},
        )

    def test_published_revision_reported_frozen_on_import(self):
        ref = self.approved()
        self.service.publish(
            self.p, {"title": "published", "publication_key": "p", "candidates": [ref]}
        )
        repeated = self.imported()[0]
        self.assertTrue(repeated["frozen"])
        self.assertEqual(repeated["frozen_status"], "published")

    def test_source_registry_keeps_running_health(self):
        source = {
            "source_id": "source-test",
            "name": "Test",
            "url": "https://example.com/feed",
            "slices": ["model"],
            "method": "rss",
            "enabled": True,
            "core_daily": True,
            "health": "not_checked",
            "audit": {},
        }
        self.service.register_sources(self.p, [source])
        row = self.db.tables["intel_sources"][0]
        row["health"] = "success_new"
        self.service.register_sources(self.p, [{**source, "name": "New name"}])
        self.assertEqual(row["health"], "success_new")
        self.assertEqual(row["name"], "New name")

    def test_candidate_page_marks_exact_frozen_revision(self):
        ref = self.approved()
        self.service.publish(
            self.p, {"title": "page", "publication_key": "page", "candidates": [ref]}
        )
        row = self.service.candidates_page(self.p)["records"][0]
        self.assertTrue(row["frozen"])
        self.assertEqual(row["frozen_status"], "published")

    def test_source_health_reads_terminal_run_not_plan(self):
        source = {
            "source_id": "source-test",
            "name": "Test",
            "url": "https://example.com/feed",
            "slices": ["model"],
            "method": "rss",
            "enabled": True,
            "core_daily": True,
            "health": "not_checked",
            "audit": {},
        }
        self.service.register_sources(self.p, [source])
        observed = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
        self.service.record_run(
            self.p,
            {
                "run_id": "source-observed",
                "payload": {
                    "status": "complete",
                    "expected_source_ids": [source["source_id"]],
                    "source_runs": [
                        {
                            "source_id": source["source_id"],
                            "url": source["url"],
                            "status": "success_empty",
                            "checked_at": observed,
                        }
                    ],
                },
            },
        )
        row = self.service.source_health_page(self.p)["records"][0]
        self.assertEqual(row["health"], "success_empty")
        self.assertEqual(row["checked_at"], observed)
        self.assertEqual(row["last_run_id"], "source-observed")

    def test_editorial_feed_excludes_boards_before_count_and_paging(self):
        day = fixture()["date"]
        base = {
            "tenant": self.p.tenant,
            "record_type": "item",
            "status": "published",
            "date": day,
            "importance": 4,
            "published_at": "2026-11-27T08:00:00Z",
            "medium": "text",
            "revision": "fixture-revision",
        }
        rows = [
            {
                **base,
                "board_id": board,
                "item_id": board,
                "domain": "agent",
                "source_type": "benchmark",
                "title": board,
            }
            for board in ["github", "producthunt"]
        ]
        rows.extend(
            [
                {
                    **base,
                    "board_id": "",
                    "item_id": "evaluation",
                    "domain": "model",
                    "source_type": "benchmark",
                    "title": "Actual evaluation",
                },
                {
                    **base,
                    "board_id": None,
                    "item_id": "legacy",
                    "domain": "agent",
                    "source_type": "blog",
                    "title": "Legacy article",
                },
            ]
        )
        self.db.tables[TABLE_FROZEN] = rows
        first = self.service.library(self.p, view="editorial", limit=1)
        second = self.service.library(self.p, view="editorial", limit=1, offset=1)
        self.assertEqual(first["total"], 2)
        self.assertTrue(first["has_more"])
        self.assertEqual(first["items"][0]["item_id"], "evaluation")
        self.assertEqual(second["items"][0]["item_id"], "legacy")
        self.assertFalse(second["has_more"])
        benchmark = self.service.library(self.p, view="editorial", slice="benchmark")
        self.assertEqual([x["item_id"] for x in benchmark["items"]], ["evaluation"])
        agent = self.service.library(self.p, view="editorial", slice="agent")
        self.assertEqual([x["item_id"] for x in agent["items"]], ["legacy"])
        self.assertEqual(self.service.library(self.p)["total"], 4)
        self.assertEqual(len(self.db.tables[TABLE_FROZEN]), 4)

    def test_recent_empty_section_does_not_replace_window_with_history(self):
        item = fixture()
        item["domain"] = "vc"
        ref = self.imported([item])[0]
        self.service.review(
            self.p, {**ref, "decision": "approved", "comment": "fixture"}
        )
        self.service.publish(
            self.p,
            {"title": "history", "publication_key": "history", "candidates": [ref]},
        )
        frozen = next(
            r for r in self.db.tables[TABLE_FROZEN] if r["record_type"] == "item"
        )
        frozen["date"] = (
            datetime.now(ZoneInfo("Asia/Shanghai")).date() - timedelta(days=3)
        ).isoformat()
        recent = self.service.library(self.p, range="3d", slice="vc", view="editorial")
        history = self.service.library(
            self.p, range="all", slice="vc", view="editorial", limit=1
        )
        self.assertEqual(recent["total"], 0)
        self.assertEqual(history["total"], 1)
        self.assertEqual(history["items"][0]["item_id"], ref["item_id"])

    def test_http_feed_default_is_editorial(self):
        from unittest.mock import patch
        from app.handler_library import list_library

        with (
            patch("app.handler_library.require_reader", return_value=self.p),
            patch(
                "app.handler_library.service.library", return_value={"items": []}
            ) as library,
        ):
            list_library(object())
        self.assertEqual(library.call_args.args[-1], "editorial")

    def test_invalid_library_view_rejected(self):
        self.assert_status(
            422, lambda: self.service.library(self.p, view="unsupported")
        )
        self.assertEqual(self.db.calls, [])



if __name__ == "__main__":
    unittest.main()
