"""Offline collection helpers. Browser/official MCP supply all observed content.

This CLI never reads credentials, fetches pages, changes schedules or publishes.
Outputs are exclusive-create files so historical evidence is not overwritten.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app/server"))
from app.collection_pipeline import (
    collection_plan,
    dispatch_guard,
    parse_observed_feed,
    publication_metrics,
    select_for_deep_read,
    shortlist,
)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def run(args):
    if args.command == "plan":
        return collection_plan(read(args.config), args.started_at)
    if args.command == "guard":
        return dispatch_guard(
            read(args.plan),
            args.now,
            args.stage,
            media_text_available=args.original_transcript_available,
        )
    if args.command == "feed":
        return parse_observed_feed(
            Path(args.input).read_text(encoding="utf-8"),
            args.source_url,
            args.observed_at,
        )
    if args.command == "queue":
        plan = read(args.plan)
        used = read(args.used) if args.used else []
        candidates = read(args.candidates)
        if len(candidates) > plan["max_candidates"]:
            raise ValueError("candidate_budget_exceeded")
        remaining = max(0, plan["max_deep_reads"] - len(used))
        return {
            "queue": select_for_deep_read(
                candidates, used, limit=remaining, per_slice=plan["reserve_per_slice"]
            ),
            "remaining_deep_reads": remaining,
            "execution_performed": False,
        }
    if args.command == "shortlist":
        return shortlist(
            read(args.items),
            read(args.review_facts),
            read(args.observations),
            args.day,
            maximum=args.maximum,
        )
    data = read(args.library)
    if "data" in data and "structuredContent" in data["data"]:
        data = data["data"]["structuredContent"]["result"]
    if isinstance(data, dict) and data.get("has_more"):
        raise ValueError("library_pagination_incomplete")
    items = data["items"] if isinstance(data, dict) else data
    return publication_metrics(items, day=args.day)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument(
        "--config", default=str(ROOT / "skills/references/core-sources.json")
    )
    plan.add_argument("--started-at", required=True)
    guard = sub.add_parser("guard")
    guard.add_argument("--plan", required=True)
    guard.add_argument("--now", required=True)
    guard.add_argument(
        "--stage",
        choices=["discovery", "text", "board", "media", "closeout"],
        required=True,
    )
    guard.add_argument("--original-transcript-available", action="store_true")
    feed = sub.add_parser("feed")
    feed.add_argument("--input", required=True)
    feed.add_argument("--source-url", required=True)
    feed.add_argument("--observed-at", required=True)
    queue = sub.add_parser("queue")
    queue.add_argument("--plan", required=True)
    queue.add_argument("--candidates", required=True)
    queue.add_argument("--used")
    selection = sub.add_parser("shortlist")
    selection.add_argument("--items", required=True)
    selection.add_argument("--review-facts", required=True)
    selection.add_argument("--observations", required=True)
    selection.add_argument("--day", required=True)
    selection.add_argument("--maximum", type=int, default=25)
    metrics = sub.add_parser("metrics")
    metrics.add_argument("--library", required=True)
    metrics.add_argument("--day")
    for command in (plan, guard, feed, queue, selection, metrics):
        command.add_argument("--out", required=True)
    args = parser.parse_args()
    result = run(args)
    with Path(args.out).open("x", encoding="utf-8") as output:
        json.dump(result, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write("\n")
    print(args.out)


if __name__ == "__main__":
    main()
