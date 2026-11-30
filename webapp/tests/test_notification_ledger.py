"""Offline notification tests, no real messages or accounts."""

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from app.identity import Principal
from app.intel_service import IntelService
from fastapi import HTTPException
from test_intel_service import FakeDB

from app import notification_ledger as ledger


class NotificationTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.site_config = patch.dict("os.environ", {"INTEL_SITE_URL": "https://example.org"})
        self.site_config.start()
        self.addCleanup(self.site_config.stop)
        self.db = FakeDB()
        self.service = IntelService(self.db)
        self.actor = Principal("editor.fixture", "admin")
        self.day = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()

    def reserve(self):
        return ledger.reserve(
            self.service, self.actor, self.day, "failed", reason="no_eligible_items"
        )

    def test_reservation_only_once(self):
        self.assertTrue(self.reserve()["send_allowed"])
        again = self.reserve()
        self.assertFalse(again["send_allowed"])
        self.assertEqual(again["state"], "reserved")

    def test_no_unpublished_success_message(self):
        with self.assertRaises(HTTPException) as error:
            ledger.reserve(
                self.service, self.actor, self.day, "updated", publication_id="not-real"
            )
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.db.tables, {})

    def test_sent_terminal_and_idempotent(self):
        reservation = self.reserve()
        key = reservation["notification_key"]
        ledger.confirm(
            self.service, self.actor, key, "sent", receipt_id="om_offlinefixture"
        )
        self.assertEqual(
            ledger.confirm(
                self.service, self.actor, key, "sent", receipt_id="om_offlinefixture"
            )["state"],
            "sent",
        )
        self.assertFalse(self.reserve()["send_allowed"])
        with self.assertRaises(HTTPException):
            ledger.confirm(
                self.service, self.actor, key, "unknown", error_code="network"
            )

    def test_unknown_cannot_resend_can_reconcile_real_receipt(self):
        key = self.reserve()["notification_key"]
        ledger.confirm(self.service, self.actor, key, "unknown", error_code="timeout")
        self.assertFalse(self.reserve()["send_allowed"])
        ledger.confirm(
            self.service, self.actor, key, "sent", receipt_id="om_readbackfixture"
        )
        self.assertTrue(
            ledger.status(self.service, self.actor, day=self.day)["notification"][
                "receipt_confirmed"
            ]
        )

    def test_failed_requires_manual_reconciliation(self):
        key = self.reserve()["notification_key"]
        ledger.confirm(self.service, self.actor, key, "failed", error_code="forbidden")
        with self.assertRaises(HTTPException):
            ledger.confirm(
                self.service, self.actor, key, "sent", receipt_id="om_fixture"
            )
        self.assertFalse(self.reserve()["send_allowed"])

    def test_missing_receipt_cannot_claim_sent(self):
        key = self.reserve()["notification_key"]
        with self.assertRaises(HTTPException):
            ledger.confirm(self.service, self.actor, key, "sent")
        self.assertEqual(
            ledger.status(self.service, self.actor, day=self.day)["notification"][
                "state"
            ],
            "reserved",
        )

    def test_reader_cannot_reserve(self):
        with self.assertRaises(HTTPException) as error:
            ledger.reserve(
                self.service,
                Principal("reader.fixture", "reader"),
                self.day,
                "failed",
                reason="no_eligible_items",
            )
        self.assertEqual(error.exception.status_code, 403)
        self.assertEqual(self.db.tables, {})

    def test_safe_message_has_status_and_site_only(self):
        message = self.reserve()["message"]
        self.assertIn(ledger.site_url(), message)
        self.assertIn("没有合格新增", message)
        self.assertNotIn("原文", message)


if __name__ == "__main__":
    unittest.main()
