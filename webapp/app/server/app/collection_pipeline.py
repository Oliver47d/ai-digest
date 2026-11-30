"""Pure collection planning, read-content parsing and output accounting.

No network, authentication, database writes or scheduling. A Browser Use executor
supplies observations; these helpers never mark an article verified or approve it.
"""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

from .contracts.intel_contract import issues, validate_items

SLICES = ("model", "agent", "hardware", "vc", "opinion", "paper", "benchmark", "media")
TEXT_SLICES = SLICES[:-1]
BOARDS = {"github", "producthunt"}
PRIMARY_CHECKS = (
    "primary_source",
    "original_date",
    "verbatim_evidence",
    "independent_review",
    "substantive_change",
    "not_pre_release",
    "not_already_frozen",
)


def aware_time(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("timezone_required")
    return result


def content_slices(item: dict) -> tuple[str, ...]:
    """Tags/type/medium are slices, not new domain enum values."""
    if item.get("leaderboard", {}).get("id", item.get("board_id")) in BOARDS:
        return ()
    values = []
    if item.get("domain") in TEXT_SLICES:
        values.append(item["domain"])
    if item.get("source_type") == "paper":
        values.append("paper")
    if item.get("source_type") == "benchmark":
        values.append("benchmark")
    if item.get("medium") in {"video", "podcast"}:
        values.append("media")
    return tuple(dict.fromkeys(values))


def collection_plan(config: dict, started_at: str) -> dict:
    """List every enabled source once; reserve time for prose and closeout."""
    start = aware_time(started_at)
    budget = config["budget"]
    minutes = budget["max_minutes"]
    if type(minutes) is not int or minutes < 10:
        raise ValueError("invalid_wall_clock_budget")
    tasks, seen_ids, seen_urls = [], set(), set()
    for source in config["sources"]:
        if not source.get("enabled") or not source.get("core_daily"):
            continue
        sid, url = source["source_id"], source["url"]
        if sid in seen_ids:
            raise ValueError("duplicate_source_id")
        seen_ids.add(sid)
        if url in seen_urls:
            raise ValueError("duplicate_task_url_merge_source_config")
        seen_urls.add(url)
        task = {
            key: source[key] for key in ("source_id", "name", "url", "method", "slices")
        }
        # Media-only sources are deferred. Shared sources still serve text slices.
        task["stage"] = "media" if set(task["slices"]) == {"media"} else "discovery"
        task["priority"] = 0 if "vc" in task["slices"] and source.get("audit") else 1
        tasks.append(task)
    if len(tasks) > budget["max_sources"]:
        raise ValueError("source_budget_exceeded")
    tasks.sort(key=lambda task: (task["stage"] == "media", task["priority"]))
    return {
        "started_at": start.isoformat(),
        "day": start.astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat(),
        "pacific_day": start.astimezone(ZoneInfo("America/Los_Angeles"))
        .date()
        .isoformat(),
        "deadline": (start + timedelta(minutes=minutes)).isoformat(),
        "discovery_until": (start + timedelta(minutes=minutes * 0.25)).isoformat(),
        "text_until": (start + timedelta(minutes=minutes * 0.75)).isoformat(),
        "media_until": (start + timedelta(minutes=minutes - 7)).isoformat(),
        "closeout_reserved_minutes": 7,
        "max_candidates": budget["max_candidates"],
        "max_deep_reads": budget["max_deep_reads"],
        "reserve_per_slice": budget["reserve_deep_reads_per_slice"],
        "expected_source_ids": [task["source_id"] for task in tasks],
        "tasks": tasks,
        "scope": "plan_only_not_source_execution_or_article_verification",
    }


def dispatch_guard(
    plan: dict, now: str, stage: str, *, media_text_available=False
) -> dict:
    """Prevent new work after its budget. Cannot cancel a pending user handoff."""
    current = aware_time(now)
    cutoffs = {
        "discovery": "discovery_until",
        "text": "text_until",
        "board": "media_until",
        "media": "media_until",
        "closeout": "deadline",
    }
    if stage not in cutoffs:
        raise ValueError("unknown_stage")
    if current < aware_time(plan["started_at"]):
        return {"allowed": False, "reason": "clock_before_execution"}
    if current >= aware_time(plan[cutoffs[stage]]):
        return {"allowed": False, "reason": "stage_budget_exhausted"}
    if stage == "media" and current < aware_time(plan["text_until"]):
        return {"allowed": False, "reason": "text_phase_not_finished"}
    if stage == "media" and media_text_available is not True:
        return {
            "allowed": False,
            "reason": "original_transcript_required_before_player",
        }
    return {"allowed": True, "reason": "within_budget"}


def _tag(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _child(element: ET.Element, name: str) -> str | None:
    node = next((child for child in element if _tag(child) == name), None)
    return "".join(node.itertext()).strip() if node is not None else None


def _source_day(value: str | None) -> str | None:
    if not value:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return date.fromisoformat(value).isoformat()
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (ValueError, TypeError):
            return None
    # Retain the publisher's calendar date; do not invent its timezone.
    return parsed.date().isoformat()


def parse_observed_feed(text: str, source_url: str, observed_at: str) -> dict:
    """Parse already-read RSS/Atom, never fetch it. Malformed XML fails closed."""
    aware_time(observed_at)
    match = re.search(r"<(?:[\w.-]+:)?(?:rss|feed|RDF)(?:\s|>)", text)
    if not match:
        raise ValueError("observed_content_is_not_feed_xml")
    root = ET.fromstring(text[match.start() :])
    if _tag(root) not in {"rss", "feed", "RDF"}:
        raise ValueError("unknown_feed_root")
    entries = []
    for node in root.iter():
        kind = _tag(node)
        if kind not in {"item", "entry"}:
            continue
        raw_date = (
            _child(node, "pubDate") if kind == "item" else _child(node, "published")
        )
        if kind == "item" and not raw_date:
            raw_date = _child(node, "date")  # RSS Dublin Core publication date.
        updated = _child(node, "updated")
        url = _child(node, "link")
        if kind == "entry":
            link = next(
                (
                    child
                    for child in node
                    if _tag(child) == "link"
                    and child.get("rel", "alternate") == "alternate"
                ),
                None,
            )
            url = link.get("href") if link is not None else None
        entries.append(
            {
                "title": _child(node, "title"),
                "url": url,
                "original_date_raw": raw_date,
                "date": _source_day(raw_date),
                "source_updated_at": updated,
                "date_status": "publication_date_present"
                if _source_day(raw_date)
                else "needs_original_page",
                "verification_status": "unverified",
            }
        )
    return {
        "source_url": source_url,
        "observed_at": observed_at,
        "entries": entries,
        "scope": "already_read_feed_only_not_full_article_verification",
    }


def select_for_deep_read(
    candidates: list[dict], used: list[dict], *, limit: int, per_slice: int = 5
) -> list[dict]:
    """Fair queue from discovered records, without raising importance or verifying."""
    if (
        type(limit) is not int
        or limit < 0
        or type(per_slice) is not int
        or per_slice < 0
    ):
        raise ValueError("invalid_deep_read_budget")
    counts = Counter()
    seen = {record["url"] for record in used}
    for record in used:
        counts.update(set(record.get("slices", [])))
    pool = []
    for record in candidates:
        if record["url"] in seen or record.get("kind") == "board":
            continue
        if record.get("pre_release") or record.get("build_only"):
            continue
        slices = set(record.get("slices", []))
        if not slices <= set(SLICES):
            raise ValueError("unknown_slice")
        if slices == {"media"}:
            continue
        if record.get("medium") in {"video", "podcast"} and not record.get(
            "transcript_available"
        ):
            continue
        seen.add(record["url"])
        pool.append(record)
    chosen = []
    # First cover under-served prose slices; shared material is read only once.
    for _ in range(per_slice):
        for slice_name in TEXT_SLICES:
            if len(chosen) >= limit:
                return chosen
            if counts[slice_name] >= per_slice:
                continue
            record = next(
                (row for row in pool if slice_name in row.get("slices", [])), None
            )
            if record is not None:
                pool.remove(record)
                chosen.append(record)
                counts.update(set(record.get("slices", [])))
    chosen.extend(pool[: max(0, limit - len(chosen))])
    return chosen


def evidence_matches(item: dict, observations: dict[str, str]) -> bool:
    """Require different literal excerpts on the actual primary source text."""
    primary = {
        row["url"] for row in item.get("sources", []) if row.get("role") == "primary"
    }
    matched = {
        row["quote"]
        for row in item.get("evidence", [])
        if row.get("url") in primary
        and row.get("locator")
        and row.get("quote")
        and row["quote"] in observations.get(row["url"], "")
    }
    return len(matched) >= 2


def shortlist(
    items: list[dict],
    review_facts: dict,
    observations: dict[str, str],
    day: str,
    *,
    maximum: int = 25,
) -> dict:
    """A local selection gate, NOT approval/publication. Never change payloads."""
    today = date.fromisoformat(day)
    if type(maximum) is not int or not 1 <= maximum <= 80:
        raise ValueError("invalid_selection_budget")
    selected, pending, seen_events = [], [], set()
    for item in items:
        key = item.get("item_id", "")
        facts = review_facts.get(key, {})
        failures = []
        if issues(item, publication=True):
            failures.append("contract_invalid")
        else:
            normalized = validate_items([item], publication=True)[0]
            if any(
                normalized[name] != item.get(name) for name in ("item_id", "revision")
            ):
                failures.append("identity_revision_mismatch")
        try:
            in_window = (
                today - timedelta(days=2) <= date.fromisoformat(item["date"]) <= today
            )
        except (KeyError, ValueError, TypeError):
            in_window = False
        if not in_window:
            failures.append("outside_original_date_window")
        if type(item.get("importance")) is not int or item["importance"] < 4:
            failures.append("importance_below_gate")
        if item.get("verification_status") != "verified":
            failures.append("not_verified")
        if any(facts.get(check) is not True for check in PRIMARY_CHECKS):
            failures.append("editorial_checks_incomplete")
        if facts.get("revision") != item.get("revision"):
            failures.append("review_revision_mismatch")
        if not evidence_matches(item, observations):
            failures.append("verbatim_primary_evidence_mismatch")
        if (
            item.get("medium") in {"video", "podcast"}
            and facts.get("full_transcript") is not True
        ):
            failures.append("full_transcript_required")
        event = item.get("event_id") or item.get("url")
        if event in seen_events:
            failures.append("duplicate_event")
        if failures:
            pending.append({"item_id": key, "reasons": failures})
            continue
        seen_events.add(event)
        selected.append(item)
    # Qualified prose before optional media and boards; no forced slice quotas.
    prose = [
        item
        for item in selected
        if content_slices(item) and item.get("medium") == "text"
    ]
    queue = select_for_deep_read(
        [
            {"url": item["item_id"], "slices": list(content_slices(item))}
            for item in prose
        ],
        [],
        limit=maximum,
        per_slice=1,
    )
    by_id = {item["item_id"]: item for item in prose}
    accepted = [by_id[row["url"]] for row in queue]
    accepted += [item for item in selected if item not in prose][
        : max(0, maximum - len(accepted))
    ]
    for item in selected:
        if item not in accepted:
            pending.append(
                {"item_id": item["item_id"], "reasons": ["selection_budget_exhausted"]}
            )
    return {"items": accepted, "pending": pending, "approval_performed": False}


def publication_metrics(items: list[dict], *, day: str | None = None) -> dict:
    """Count unique frozen versions. No rankings-as-articles or item-row inflation."""
    unique = {}
    for item in items:
        key = (item["item_id"], item["revision"])
        if key in unique and unique[key] != item:
            raise ValueError("conflicting_exact_version_readback")
        unique[key] = item
    published = list(unique.values())
    if day is not None:
        date.fromisoformat(day)
        published = [
            item
            for item in published
            if item.get("published_at")
            and aware_time(item["published_at"])
            .astimezone(ZoneInfo("Asia/Shanghai"))
            .date()
            .isoformat()
            == day
        ]
    articles = [
        item
        for item in published
        if item.get("leaderboard", {}).get("id", item.get("board_id")) not in BOARDS
        and item.get("url")
        not in {
            "https://github.com/trending?since=daily",
            "https://mcp.producthunt.com/mcp",
        }
    ]
    boards = [item for item in published if item not in articles]
    count = Counter()
    for item in articles:
        count.update(content_slices(item))
    return {
        "published_versions": len(published),
        "article_count": len(articles),
        "board_snapshot_count": len(boards),
        "articles_by_slice": {key: count[key] for key in SLICES},
        "empty_slices": [key for key in SLICES if not count[key]],
        "slice_counts_overlap": True,
        "scope": "frozen_readback_only" if day else "provided_versions_only",
        "metrics_verified_by_tool": False,
    }


def review_binding(items: list[dict]) -> str:
    """Expose the precise selected versions; use canonical publish_gate for publishing."""
    refs = [
        {"item_id": item["item_id"], "revision": item["revision"]} for item in items
    ]
    return hashlib.sha256(
        json.dumps(refs, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
