"""Operational health offline tests: no real DB, no messages, no auto-repair."""

import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.clouddb import CloudDBError
from app.identity import Principal
from app.intel_service import IntelService
from fastapi import HTTPException
from test_intel_service import FakeDB

from app import operational_health as health


class HealthDB(FakeDB):
    def capabilities(self):
        self.calls.append(("capabilities", ""))
        return {
            "backend": "postgresql",
            "api_version": "v2",
            "limits": {"max_storage_bytes": 10000000},
        }


class HealthTests(unittest.TestCase):
    def setUp(self):
        self.db = HealthDB()
        self.service = IntelService(self.db)
        self.actor = Principal("editor.fixture", "admin")
        self.now = datetime.now(ZoneInfo("Asia/Shanghai"))

    def source_report(self, state="partial", age_hours=0):
        self.db.tables["intel_sources"] = [
            {
                "tenant": self.actor.tenant,
                "source_id": "source_fixture",
                "core_daily": True,
                "enabled": True,
            }
        ]
        self.db.tables["intel_runs"] = [
            {
                "tenant": self.actor.tenant,
                "run_id": "health-fixture",
                "record_type": "run",
                "status": state,
                "observed_at": (self.now - timedelta(hours=age_hours)).isoformat(),
                "payload": {
                    "expected_source_ids": ["source_fixture"],
                    "source_runs": [
                        {
                            "source_id": "source_fixture",
                            "status": "partial"
                            if state == "partial"
                            else "success_empty",
                        }
                    ],
                },
            }
        ]

    def test_missing_run_attention_not_false_success(self):
        result = health.inspect(self.service, self.actor)
        self.assertEqual(result["state"], "attention_required")
        self.assertIn("no_terminal_collection", result["warnings"])
        self.assertFalse(result["auto_repair"])
        self.assertFalse(result["message_sent"])
        self.assertIsNone(result["storage"]["physical_used_bytes"])

    def test_partial_counts_and_bounded_reads(self):
        self.source_report()
        result = health.inspect(self.service, self.actor)
        self.assertEqual(result["latest_collection"]["status_counts"], {"partial": 1})
        self.assertIn("latest_collection_partial", result["warnings"])
        self.assertEqual(len(self.db.calls), 6)
        self.assertTrue(
            all(call[0] in {"query", "capabilities"} for call in self.db.calls)
        )

    def test_stale_report_not_healthy(self):
        self.source_report("complete", age_hours=40)
        result = health.inspect(self.service, self.actor)
        self.assertIn("latest_collection_older_than_36h", result["warnings"])

    def test_reader_denied_before_db(self):
        with self.assertRaises(HTTPException):
            health.inspect(self.service, Principal("reader.fixture", "reader"))
        self.assertEqual(self.db.calls, [])

    def test_database_failure_no_fallback(self):
        def failed():
            raise CloudDBError("offline unavailable", status_code=503)

        self.db.capabilities = failed
        with self.assertRaises(HTTPException):
            health.inspect(self.service, self.actor)
        self.assertEqual(self.db.tables, {})

    def test_unknown_notice_and_running_execution_visible(self):
        self.source_report("complete")
        day = self.now.date().isoformat()
        self.db.tables["intel_runs"].extend(
            [
                {
                    "tenant": self.actor.tenant,
                    "run_id": "notify:" + day,
                    "record_type": "notification",
                    "date": day,
                    "status": "unknown",
                    "payload": {},
                },
                {
                    "tenant": self.actor.tenant,
                    "run_id": "daily-execution:" + day,
                    "record_type": "editorial_execution",
                    "date": day,
                    "status": "running",
                    "payload": {"execution_id": "health-fixture"},
                },
            ]
        )
        result = health.inspect(self.service, self.actor)
        self.assertIn("daily_execution_running", result["warnings"])
        self.assertIn("self_notification_unknown", result["warnings"])
        self.assertFalse(result["self_notification"]["send_allowed"])

    def test_capacity_is_not_billing(self):
        result = health.inspect(self.service, self.actor)
        self.assertEqual(result["storage"]["configured_capacity_bytes"], 10000000)
        self.assertFalse(result["storage"]["cost_limit_configured"])
        self.assertFalse(result["independent_monitor_job"])
