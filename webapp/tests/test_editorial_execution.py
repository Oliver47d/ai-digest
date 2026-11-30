"""Offline day-claim tests. No remote writes, accounts or messages."""

from __future__ import annotations

import copy
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

from app.clouddb import CloudDBError
from app.identity import Principal
from app.intel_service import IntelService
from fastapi import HTTPException
from test_intel_service import FakeDB

from app import editorial_execution as execution


class UniqueRunDB(FakeDB):
    def __init__(self):
        super().__init__()
        self.lock = threading.Lock()

    def insert_record(self, table, body):
        with self.lock:
            if any(
                r["tenant"] == body["tenant"] and r["run_id"] == body["run_id"]
                for r in self.tables.get(table, [])
            ):
                raise CloudDBError("unique run conflict", status_code=409)
            return super().insert_record(table, body)


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.db = UniqueRunDB()
        self.service = IntelService(self.db)
        self.actor = Principal("editor.fixture", "admin")
        self.day = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        self.execution_id = "offline-execution-01"

    def begin(self, actor=None, execution_id=None):
        return execution.begin(
            self.service,
            actor or self.actor,
            self.day,
            execution_id or self.execution_id,
        )

    def finish(self, key, outcome="unknown", **extra):
        return execution.finish(
            self.service, self.actor, key, self.execution_id, outcome, **extra
        )

    def seed_success(self, status="partial"):
        self.db.tables.setdefault("intel_runs", []).append(
            {
                "_id": "collection-fixture",
                "tenant": self.actor.tenant,
                "run_id": "offline-collection",
                "record_type": "run",
                "status": status,
                "observed_at": datetime.now(ZoneInfo("UTC")).isoformat(),
            }
        )
        self.db.tables.setdefault("intel_frozen", []).append(
            {
                "_id": "manifest-fixture",
                "tenant": self.actor.tenant,
                "publication_key": "offline-publication",
                "record_type": "manifest",
                "status": "published",
                "item_count": "1",
                "published_at": datetime.now(ZoneInfo("UTC")).isoformat(),
            }
        )

    def test_first_claim_only(self):
        self.assertTrue(self.begin()["acquired"])
        self.assertFalse(self.begin()["acquired"])
        self.assertFalse(self.begin(execution_id="another-execution")["acquired"])
        self.assertEqual(len(self.db.tables["intel_runs"]), 1)

    def test_reader_rejected(self):
        with self.assertRaises(HTTPException) as context:
            self.begin(actor=Principal("reader.fixture", "reader"))
        self.assertEqual(context.exception.status_code, 403)
        self.assertEqual(self.db.tables, {})

    def test_wrong_day_rejected(self):
        with self.assertRaises(HTTPException):
            execution.begin(self.service, self.actor, "2000-01-01", self.execution_id)
        self.assertEqual(self.db.tables, {})

    def test_other_execution_cannot_finish(self):
        key = self.begin()["execution_key"]
        with self.assertRaises(HTTPException):
            execution.finish(
                self.service,
                self.actor,
                key,
                "another-execution",
                "unknown",
                failure_code="interrupted",
            )
        self.assertEqual(self.db.tables["intel_runs"][0]["status"], "running")

    def test_complete_requires_real_batch(self):
        key = self.begin()["execution_key"]
        with self.assertRaises(HTTPException):
            self.finish(key, "complete")
        self.assertEqual(self.db.tables["intel_runs"][0]["status"], "running")

    def test_partial_cannot_be_complete(self):
        key = self.begin()["execution_key"]
        self.seed_success("partial")
        with self.assertRaises(HTTPException):
            self.finish(
                key,
                "complete",
                collection_run_id="offline-collection",
                publication_key="offline-publication",
            )
        result = self.finish(
            key,
            "partial",
            collection_run_id="offline-collection",
            publication_key="offline-publication",
        )
        self.assertEqual(result["state"], "partial")

    def test_unknown_terminal_no_replay(self):
        key = self.begin()["execution_key"]
        result = self.finish(key, failure_code="unknown_write")
        self.assertEqual(result["state"], "unknown")
        self.assertFalse(self.begin()["acquired"])
        self.assertFalse(self.finish(key, failure_code="unknown_write")["changed"])
        with self.assertRaises(HTTPException):
            self.finish(key, "failed", failure_code="publication_failed")

    def test_uncategorized_error_rejected(self):
        key = self.begin()["execution_key"]
        with self.assertRaises(HTTPException):
            self.finish(key, failure_code="raw secret error payload")

    def test_complete_terminal_verified(self):
        key = self.begin()["execution_key"]
        self.seed_success("complete")
        result = self.finish(
            key,
            "complete",
            collection_run_id="offline-collection",
            publication_key="offline-publication",
        )
        self.assertEqual(result["state"], "complete")
        self.assertFalse(self.begin()["acquired"])

    def test_partial_empty_does_not_need_fake_batch(self):
        key = self.begin()["execution_key"]
        self.seed_success("partial")
        self.db.tables["intel_frozen"] = []
        result = self.finish(key, "partial", collection_run_id="offline-collection")
        self.assertEqual(result["state"], "partial")

    def test_failed_report_cannot_finish_success(self):
        key = self.begin()["execution_key"]
        self.seed_success("failed")
        with self.assertRaises(HTTPException):
            self.finish(key, "partial", collection_run_id="offline-collection")

    def test_old_report_cannot_finish_success(self):
        key = self.begin()["execution_key"]
        self.seed_success("complete")
        self.db.tables["intel_runs"][-1]["observed_at"] = "2000-01-01T00:00:00Z"
        with self.assertRaises(HTTPException):
            self.finish(
                key,
                "complete",
                collection_run_id="offline-collection",
                publication_key="offline-publication",
            )

    def test_verified_empty_report_no_publication(self):
        key = self.begin()["execution_key"]
        self.seed_success("no_new_items")
        result = self.finish(
            key, "no_new_items", collection_run_id="offline-collection"
        )
        self.assertEqual(result["state"], "no_new_items")
        with self.assertRaises(HTTPException):
            self.finish(
                key,
                "complete",
                collection_run_id="offline-collection",
                publication_key="offline-publication",
            )

    def test_unknown_insert_not_replayed(self):
        original_insert = self.db.insert_record

        def write_then_timeout(table, body):
            original_insert(table, body)
            raise CloudDBError("offline response timeout", status_code=503)

        self.db.insert_record = write_then_timeout
        with self.assertRaises(HTTPException):
            self.begin()
        self.assertFalse(self.begin()["acquired"])
        self.assertEqual(len(self.db.tables["intel_runs"]), 1)

    def test_concurrent_claim_unique_index(self):
        barrier = threading.Barrier(2)
        original_lookup = self.service.lookup
        calls = threading.local()

        def race_lookup(*args):
            row = original_lookup(*args)
            if not getattr(calls, "observed", False):
                calls.observed = True
                barrier.wait(timeout=4)
            return row

        self.service.lookup = race_lookup
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(self.begin, execution_id="parallel-execution-" + str(i))
                for i in range(2)
            ]
            results = [f.result(timeout=5) for f in futures]
        self.assertEqual(sum(r["acquired"] for r in results), 1)
        self.assertEqual(len(self.db.tables["intel_runs"]), 1)

    def test_finish_compare_and_set_rejects_race(self):
        key = self.begin()["execution_key"]
        original_update = self.db.update_records

        def concurrent_change(table, body):
            self.db.tables[table][0]["status"] = "unknown"
            return original_update(table, copy.deepcopy(body))

        self.db.update_records = concurrent_change
        with self.assertRaises(HTTPException) as context:
            self.finish(key, failure_code="interrupted")
        self.assertEqual(context.exception.status_code, 409)
