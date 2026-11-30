"""Pure planning/parsing/accounting regression tests, no remote calls."""

import copy
import json
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app/server"))
from app.collection_pipeline import (
    PRIMARY_CHECKS,
    collection_plan,
    dispatch_guard,
    parse_observed_feed,
    publication_metrics,
    select_for_deep_read,
    shortlist,
)
from app.contracts.intel_contract import normalize

START = "2026-11-30T08:30:00+08:00"


def config():
    return json.loads((ROOT / "skills/references/core-sources.json").read_text())


def item(url="https://example.org/one", domain="model", medium="text"):
    return normalize(
        {
            "title": "Offline fixture",
            "url": url,
            "date": "2026-11-29",
            "org_or_author": "Fixture",
            "domain": domain,
            "source_type": "blog",
            "medium": medium,
            "source_language": "en",
            "importance": 4,
            "summary": "Offline test only.",
            "key_points": ["One", "Two"],
            "why_it_matters": "Offline test only.",
            "verification_status": "verified",
            "sources": [{"url": url, "role": "primary", "language": "en"}],
            "evidence": [
                {"url": url, "quote": quote, "locator": "fixture"}
                for quote in ("First full sentence.", "Second full sentence.")
            ],
        }
    )


def facts(row):
    return {
        row["item_id"]: {
            **dict.fromkeys(PRIMARY_CHECKS, True),
            "revision": row["revision"],
        }
    }


class PlanTests(unittest.TestCase):
    def test_all_94_kept_and_media_only_last(self):
        plan = collection_plan(config(), START)
        self.assertEqual(len(plan["tasks"]), 94)
        self.assertEqual(len(set(plan["expected_source_ids"])), 94)
        stages = [row["stage"] for row in plan["tasks"]]
        self.assertEqual(stages, sorted(stages, key=lambda stage: stage == "media"))
        self.assertEqual(plan["pacific_day"], "2026-11-29")
        self.assertEqual(plan["deadline"], "2026-11-30T09:15:00+08:00")

    def test_duplicate_identity_or_url_rejected(self):
        cfg = config()
        cfg["sources"].append(copy.deepcopy(cfg["sources"][0]))
        with self.assertRaises(ValueError):
            collection_plan(cfg, START)

    def test_timezone_required(self):
        with self.assertRaises(ValueError):
            collection_plan(config(), "2026-11-30T08:30:00")

    def test_media_guard_requires_original_text(self):
        plan = collection_plan(config(), START)
        media_time = plan["text_until"]
        self.assertFalse(dispatch_guard(plan, media_time, "media")["allowed"])
        self.assertTrue(
            dispatch_guard(plan, media_time, "media", media_text_available=True)[
                "allowed"
            ]
        )
        self.assertFalse(
            dispatch_guard(plan, START, "media", media_text_available=True)["allowed"]
        )
        self.assertFalse(
            dispatch_guard(plan, "2026-11-30T08:29:00+08:00", "text")["allowed"]
        )

    def test_no_new_text_after_cutoff(self):
        plan = collection_plan(config(), START)
        self.assertFalse(dispatch_guard(plan, plan["text_until"], "text")["allowed"])
        self.assertFalse(dispatch_guard(plan, plan["deadline"], "closeout")["allowed"])
        self.assertTrue(dispatch_guard(plan, plan["text_until"], "closeout")["allowed"])


class FeedTests(unittest.TestCase):
    def parse(self, xml):
        return parse_observed_feed(xml, "https://example.org/feed", START)

    def test_rfc_date_with_t_is_not_mistaken_for_iso(self):
        row = self.parse(
            "<rss><channel><item><title>One</title><link>https://example.org/a</link>"
            "<pubDate>Tue, 24 Nov 2026 17:00:00 GMT</pubDate></item></channel></rss>"
        )["entries"][0]
        self.assertEqual(row["date"], "2026-11-24")
        self.assertEqual(row["verification_status"], "unverified")

    def test_browser_prefix_removed_not_malformed_xml_repaired(self):
        self.assertEqual(
            len(
                self.parse("Browser XML style message\n<rss><channel/></rss>")[
                    "entries"
                ]
            ),
            0,
        )
        with self.assertRaises(ET.ParseError):
            self.parse("<rss><channel></rss>")

    def test_atom_updated_is_not_publication_day(self):
        row = self.parse(
            '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Release</title>'
            '<link href="https://example.org/release"/>'
            "<updated>2026-11-30T00:00:00Z</updated></entry></feed>"
        )["entries"][0]
        self.assertIsNone(row["date"])
        self.assertEqual(row["date_status"], "needs_original_page")

    def test_feed_is_not_success_empty_when_not_xml(self):
        with self.assertRaises(ValueError):
            self.parse("Loading...")


class QueueTests(unittest.TestCase):
    def test_agent_updates_cannot_starve_other_slices(self):
        candidates = [
            {"url": f"https://example.org/agent{i}", "slices": ["agent"]}
            for i in range(30)
        ]
        candidates += [
            {"url": f"https://example.org/{name}", "slices": [name]}
            for name in ("model", "hardware", "vc", "opinion", "paper", "benchmark")
        ]
        result = select_for_deep_read(candidates, [], limit=7)
        self.assertEqual(
            {name for row in result for name in row["slices"]},
            {"agent", "model", "hardware", "vc", "opinion", "paper", "benchmark"},
        )

    def test_shared_source_once_and_no_previews(self):
        candidates = [
            {"url": "https://example.org/shared", "slices": ["model", "paper"]}
        ]
        candidates += [
            {"url": "https://example.org/shared", "slices": ["benchmark"]},
            {"url": "https://example.org/rc", "slices": ["agent"], "pre_release": True},
            {"url": "https://example.org/video", "slices": ["media"]},
        ]
        self.assertEqual(len(select_for_deep_read(candidates, [], limit=80)), 1)

    def test_used_reads_and_budget(self):
        candidate = {"url": "https://example.org/a", "slices": ["model"]}
        self.assertEqual(select_for_deep_read([candidate], [candidate], limit=2), [])
        self.assertEqual(select_for_deep_read([candidate], [], limit=0), [])


class GateTests(unittest.TestCase):
    def test_validated_evidence_does_not_auto_approve(self):
        row = item()
        result = shortlist(
            [row],
            facts(row),
            {row["url"]: "First full sentence. Second full sentence."},
            "2026-11-30",
        )
        self.assertEqual(result["items"], [row])
        self.assertFalse(result["approval_performed"])

    def test_no_evidence_no_inflation_no_old_news(self):
        for field, value in (
            ("importance", 3),
            ("date", "2026-11-26"),
            ("verification_status", "unverified"),
        ):
            row = item()
            row[field] = value
            original = copy.deepcopy(row)
            result = shortlist(
                [row],
                facts(row),
                {row["url"]: "First full sentence. Second full sentence."},
                "2026-11-30",
            )
            self.assertEqual(result["items"], [])
            self.assertEqual(row, original)
        row = item()
        result = shortlist(
            [row], facts(row), {row["url"]: "First full sentence."}, "2026-11-30"
        )
        self.assertEqual(result["items"], [])

    def test_revision_binding_and_all_checks(self):
        row = item()
        checks = facts(row)
        checks[row["item_id"]]["revision"] = "stale"
        result = shortlist([row], checks, {}, "2026-11-30")
        self.assertIn("review_revision_mismatch", result["pending"][0]["reasons"])

    def test_forged_revision_rejected(self):
        row = {**item(), "revision": "forged"}
        result = shortlist(
            [row],
            facts(row),
            {row["url"]: "First full sentence. Second full sentence."},
            "2026-11-30",
        )
        self.assertIn("identity_revision_mismatch", result["pending"][0]["reasons"])
        self.assertEqual(result["items"], [])

    def test_full_transcript_required_for_media(self):
        row = item(medium="podcast")
        result = shortlist(
            [row],
            facts(row),
            {row["url"]: "First full sentence. Second full sentence."},
            "2026-11-30",
        )
        self.assertEqual(result["items"], [])


class MetricsTests(unittest.TestCase):
    def test_separate_articles_boards_and_duplicate_versions(self):
        article = item()
        board = {
            **item("https://github.com/trending?since=daily", "agent"),
            "leaderboard": {"id": "github"},
            "ranking": [{"name": "one"}],
        }
        result = publication_metrics([article, article, board])
        self.assertEqual(result["article_count"], 1)
        self.assertEqual(result["board_snapshot_count"], 1)
        self.assertEqual(result["published_versions"], 2)
        self.assertEqual(result["articles_by_slice"]["agent"], 0)

    def test_update_day_not_original_date_for_new_count(self):
        row = {**item(), "published_at": "2026-11-30T09:50:00+08:00"}
        self.assertEqual(
            publication_metrics([row], day="2026-11-30")["article_count"], 1
        )
        self.assertEqual(
            publication_metrics([row], day="2026-11-29")["article_count"], 0
        )

    def test_day_count_converts_utc_to_shanghai(self):
        row = {**item(), "published_at": "2026-11-29T23:50:00Z"}
        self.assertEqual(
            publication_metrics([row], day="2026-11-30")["article_count"], 1
        )
        self.assertEqual(
            publication_metrics([row], day="2026-11-29")["article_count"], 0
        )

    def test_conflicting_exact_version_rejected(self):
        row = item()
        with self.assertRaises(ValueError):
            publication_metrics([row, {**row, "summary": "changed"}])

    def test_summary_readback_legacy_board_url_and_slice_overlap(self):
        row = {**item(), "source_type": "paper"}
        board = item("https://mcp.producthunt.com/mcp", "agent")
        result = publication_metrics([row, board])
        self.assertEqual(result["article_count"], 1)
        self.assertEqual(result["articles_by_slice"]["paper"], 1)
        self.assertEqual(result["articles_by_slice"]["model"], 1)


if __name__ == "__main__":
    unittest.main()
