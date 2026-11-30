"""Offline tests for the official public MCP reader; no network or secrets."""

import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from collect_producthunt_mcp import CollectionError, parse_rpc, summarize

DAY = "2026-11-25"


def page(ranks, *, hidden=False, more=False):
    results = []
    for index, rank in enumerate(ranks):
        launch = {
            "name": f"Product {index}",
            "url": f"https://www.producthunt.com/posts/p{index}",
            "tagline": "A source-owned description",
            "launched_at": DAY + "T00:01:00-08:00",
            "rank": rank,
            "points": None if hidden else 0,
        }
        if hidden:
            launch["scores_hidden_until"] = DAY + "T04:00:00-08:00"
        results.append(
            {
                "url": f"https://www.producthunt.com/products/p{index}",
                "launches": [launch],
            }
        )
    return {
        "period": {"date": DAY, "launched_after": DAY, "launched_before": DAY},
        "results": results,
        "has_more": more,
        "next_cursor": "next" if more else None,
    }


class PublicMCPTests(unittest.TestCase):
    def test_json_rpc(self):
        body = json.dumps({"jsonrpc": "2.0", "id": 2, "result": {}}).encode()
        self.assertEqual(parse_rpc(body, "application/json", 2)["result"], {})

    def test_sse_response(self):
        body = b'event: message\ndata: {"jsonrpc":"2.0","id":3,"result":{"a":1}}\n\n'
        self.assertEqual(parse_rpc(body, "text/event-stream", 3)["result"], {"a": 1})

    def test_wrong_rpc_id(self):
        with self.assertRaises(CollectionError):
            parse_rpc(b'{"id":9}', "application/json", 2)

    def test_eligible_exact_ranks(self):
        value = summarize(DAY, [page([1, 2])])
        self.assertTrue(value["eligible_for_ranked_publication"])
        self.assertEqual(
            value["rows"][0]["score"], 0
        )  # Actual zero is valid, not null.
        self.assertEqual(value["rows"][0]["unit"], "官方 points")

    def test_hidden_is_not_zero_or_index(self):
        value = summarize(DAY, [page([None, None], hidden=True)])
        self.assertEqual(value["state"], "scores_hidden")
        self.assertIsNone(value["rows"][0]["rank"])
        self.assertIsNone(value["rows"][0]["score"])
        self.assertFalse(value["eligible_for_ranked_publication"])

    def test_date_drift_fails(self):
        value = page([1])
        value["period"]["date"] = "2026-11-24"
        with self.assertRaises(CollectionError):
            summarize(DAY, [value])

    def test_duplicate_page_fails(self):
        with self.assertRaises(CollectionError):
            summarize(DAY, [page([1]), page([1])])

    def test_no_reordering_or_fabricated_rank(self):
        value = summarize(DAY, [page([2, 1])])
        self.assertEqual([row["rank"] for row in value["rows"]], [2, 1])
        self.assertFalse(value["eligible_for_ranked_publication"])

    def test_competition_tie_keeps_original_rank(self):
        value = summarize(DAY, [page([1, 2, 2, 4])])
        self.assertTrue(value["eligible_for_ranked_publication"])
        self.assertEqual(value["observed_tie_rule"], "competition")
        self.assertEqual([row["rank"] for row in value["rows"]], [1, 2, 2, 4])

    def test_dense_tie_keeps_original_rank(self):
        value = summarize(DAY, [page([1, 1, 2])])
        self.assertTrue(value["eligible_for_ranked_publication"])
        self.assertEqual(value["observed_tie_rule"], "dense")

    def test_invalid_gap_or_tied_score_mismatch_not_repaired(self):
        self.assertFalse(
            summarize(DAY, [page([1, 3])])["eligible_for_ranked_publication"]
        )
        changed = page([1, 1, 3])
        changed["results"][1]["launches"][0]["points"] = 2
        self.assertFalse(summarize(DAY, [changed])["eligible_for_ranked_publication"])

    def test_api_cap_is_partial(self):
        value = summarize(DAY, [page([1], more=True)])
        self.assertEqual(value["state"], "partial_cap_reached")
        self.assertFalse(value["complete_within_api_cap"])

    def test_empty_not_error(self):
        self.assertEqual(summarize(DAY, [page([])])["state"], "success_empty")

    def test_missing_rank_without_hidden_is_review(self):
        value = summarize(DAY, [page([None])])
        self.assertEqual(value["state"], "ranking_unavailable")
        self.assertFalse(value["eligible_for_ranked_publication"])

    def test_nonpublic_launch_url_fails(self):
        value = page([1])
        value["results"][0]["launches"][0]["url"] = "http://localhost/p1"
        with self.assertRaises(CollectionError):
            summarize(DAY, [value])

    def test_builder_blocks_hidden_and_preserves_points(self):
        import hashlib

        from app.contracts.rankings_adapter import producthunt_item as build

        def source(pages):
            compact = json.dumps(
                pages, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            )
            return {
                "source_url": "https://mcp.producthunt.com/mcp",
                "tool_name": "get_product_leaderboard",
                "read_only": True,
                "snapshot_at": DAY + "T18:00:00+08:00",
                "pages": pages,
                "response_sha256": hashlib.sha256(compact.encode()).hexdigest(),
                "summary": summarize(DAY, pages),
            }

        with self.assertRaisesRegex(ValueError, "hidden|unavailable"):
            build(source([page([None, None], hidden=True)]))
        payload = build(source([page([1, 2])]))
        self.assertEqual(payload["ranking"][0]["unit"], "官方 points")
        self.assertEqual(
            payload["leaderboard"]["id"], "producthunt"
        )
        self.assertNotIn("Featured 日榜", payload["title"])

    def test_builder_rejects_changed_saved_source(self):
        from app.contracts.rankings_adapter import producthunt_item as build

        saved = {
            "source_url": "https://mcp.producthunt.com/mcp",
            "tool_name": "get_product_leaderboard",
            "read_only": True,
            "pages": [page([1, 2])],
            "response_sha256": "incorrect",
            "summary": {"date": DAY},
            "snapshot_at": DAY + "T18:00:00+08:00",
        }
        with self.assertRaisesRegex(ValueError, "hash"):
            build(saved)


if __name__ == "__main__":
    unittest.main(verbosity=2)
