"""Pure snapshot -> IntelItem adapters. No collection, writes, or authentication.

Both adapters fail closed. Product descriptions remain source-authored claims;
GitHub numerical rank denotes observed page order, not a metric-derived order.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from .intel_contract import valid_url, validate_items


def observed_day(timestamp: str, zone: str) -> str:
    observed = datetime.fromisoformat(timestamp)
    if observed.tzinfo is None:
        raise ValueError("snapshot time requires timezone")
    return observed.astimezone(ZoneInfo(zone)).date().isoformat()


def github_item(snapshot: dict) -> dict:
    url = "https://github.com/trending?since=daily"
    if snapshot.get("source_url") != url or not snapshot.get("complete_rendered_page"):
        raise ValueError("GitHub needs complete official rendered page")
    expected = {
        "entity": "Repositories",
        "spoken_language": "Any",
        "language": "Any",
        "range": "Today",
    }
    if snapshot.get("scope") != expected:
        raise ValueError("GitHub overall Today scope required")
    day = observed_day(snapshot["observed_at"], "Asia/Shanghai")
    if snapshot.get("date") != day:
        raise ValueError("GitHub snapshot date mismatch")
    rows = snapshot.get("rows")
    if not isinstance(rows, list) or not 2 <= len(rows) <= 100:
        raise ValueError("GitHub needs 2..100 observed rows")
    ranking = []
    for index, row in enumerate(rows):
        if not valid_url(row.get("url")) or not row["url"].startswith(
            "https://github.com/"
        ):
            raise ValueError("GitHub repository URL required")
        score = re.fullmatch(r"([\d,]+) stars today", row.get("stars_today_text", ""))
        if score is None:
            raise ValueError("GitHub exact stars today required")
        ranking.append(
            {
                "rank": index + 1,
                "name": row["name"],
                "url": row["url"],
                "desc": row.get("desc", ""),
                "score": int(score[1].replace(",", "")),
                "unit": "stars today",
            }
        )
    item = {
        "title": f"GitHub · {day} 整体当日 Trending",
        "url": url,
        "org_or_author": "GitHub",
        "source_type": "benchmark",
        "domain": "agent",
        "medium": "text",
        "source_language": "mixed",
        "date": day,
        "snapshot_at": snapshot["observed_at"],
        "importance": 4,
        "summary": f"在上海观察日{day}读取GitHub整体Repositories当日榜，编程语言与自然语言均为Any，共{len(rows)}个仓库。展示顺序保持页面原顺序，指标保留stars today，不按星数重新排序。仓库介绍为维护者自述，不代表本站实测。",
        "key_points": [
            "使用GitHub官方Trending页面，不用Search星标排序替代。",
            "不限制AI主题、编程语言或自然语言。",
            "数字是页面顺位，不是GitHub另行公布的排名分；stars today不是总星数。",
            "date为上海观察日，GitHub的Today指标时间窗未另行推定。",
        ],
        "why_it_matters": "提供可追溯的整体开源发现入口；热度不是代码质量、安全性或产品效果。",
        "leaderboard": {
            "id": "github",
            "scope": "Repositories / Spoken language Any / Language Any / Today",
            "period": day,
            "tie_rule": "none",
            "metric": "stars today",
            "rank_basis": "observed page order",
        },
        "ranking": ranking,
        "sources": [{"url": url, "language": "en", "role": "primary"}],
        "evidence": [
            {
                "url": url,
                "quote": "See what the GitHub community is most excited about today.",
                "locator": "Trending header; read with full page",
            },
            {
                "url": url,
                "quote": rows[1]["desc"],
                "locator": f"Second repository article: {rows[1]['name']}; exact maintainer description on Trending",
            },
        ],
        "verification_status": "verified",
        "tags": ["leaderboard-snapshot", "source-page-order"],
    }
    return validate_items([item], publication=True)[0]


def observed_tie_rule(rows: list[dict]) -> str:
    """Accept only the source's observed none/competition/dense rank sequence."""
    ranks = [row["rank"] for row in rows]
    if any(type(rank) is not int or rank < 1 for rank in ranks):
        raise ValueError("Product Hunt invalid original ranks")
    if ranks == list(range(1, len(rows) + 1)):
        return "none"
    for index in range(1, len(rows)):
        if (
            ranks[index] == ranks[index - 1]
            and rows[index]["score"] != rows[index - 1]["score"]
        ):
            raise ValueError("Product Hunt inconsistent tied points")
    for rule in ("competition", "dense"):
        last = 0
        valid = True
        for index, rank in enumerate(ranks):
            allowed = {last, index + 1} if rule == "competition" else {last, last + 1}
            if rank not in allowed:
                valid = False
                break
            last = rank
        if valid:
            return rule
    raise ValueError("Product Hunt original ranks require review")


def producthunt_item(snapshot: dict) -> dict:
    url = "https://mcp.producthunt.com/mcp"
    if (
        snapshot.get("source_url") != url
        or snapshot.get("tool_name") != "get_product_leaderboard"
        or snapshot.get("read_only") is not True
    ):
        raise ValueError("official Product Hunt read-only MCP required")
    summary = snapshot["summary"]
    day = observed_day(snapshot["snapshot_at"], "America/Los_Angeles")
    if summary.get("date") != day:
        raise ValueError("Product Hunt observation is not requested Pacific day")
    pages = snapshot["pages"]
    response_hash = hashlib.sha256(
        json.dumps(
            pages, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()
    if not pages or response_hash != snapshot.get("response_sha256"):
        raise ValueError("Product Hunt response hash mismatch")
    if pages[-1].get("has_more") is not False:
        raise ValueError("Product Hunt truncated response")
    rows = []
    for page in pages:
        period = page["period"]
        if any(
            period.get(k) != day for k in ("date", "launched_after", "launched_before")
        ):
            raise ValueError("Product Hunt period mismatch")
        for product in page["results"]:
            launches = [
                r
                for r in product["launches"]
                if str(r.get("launched_at", ""))[:10] == day
            ]
            if len(launches) != 1:
                raise ValueError("Product Hunt ambiguous launch")
            launch = launches[0]
            if (
                launch.get("scores_hidden_until")
                or type(launch.get("rank")) is not int
                or type(launch.get("points")) is not int
            ):
                raise ValueError("Product Hunt ranks/points hidden or unavailable")
            if (
                launch["points"] < 0
                or not valid_url(launch.get("url"))
                or not launch.get("name")
                or not launch.get("tagline")
            ):
                raise ValueError("Product Hunt launch fields invalid")
            rows.append(
                {
                    "rank": launch["rank"],
                    "name": launch["name"],
                    "url": launch["url"],
                    "desc": launch["tagline"],
                    "score": launch["points"],
                    "unit": "官方 points",
                }
            )
    if not 2 <= len(rows) <= 100:
        raise ValueError("Product Hunt original ranks require review")
    tie_rule = observed_tie_rule(rows)
    item = {
        "title": f"Product Hunt · {day} 官方MCP当日榜",
        "url": url,
        "org_or_author": "Product Hunt",
        "source_type": "benchmark",
        "domain": "agent",
        "medium": "text",
        "source_language": "en",
        "date": day,
        "snapshot_at": snapshot["snapshot_at"],
        "importance": 4,
        "summary": f"通过Product Hunt官方公共只读MCP获取{day}太平洋自然日榜，{len(rows)}项、{len(pages)}页，读取至has_more=false。保持官方rank、launch链接和points；不当作网页Featured子集或投票数，产品描述未经本站实测。",
        "key_points": [
            "执行时Pacific当日，不用前一天或七日榜替代。",
            "保持来源返回顺序和原始rank，不按points重排。",
            "隐藏rank/points或分页未完成时不生成可发布榜单。",
            "公共只读MCP非商用，不访问账户、管理或广告工具。",
        ],
        "why_it_matters": "用可复算的官方结构化来源做当日产品发现；不将平台热度解释为产品性能。",
        "leaderboard": {
            "id": "producthunt",
            "scope": "official MCP / platform daily / cap 100",
            "period": day,
            "tie_rule": tie_rule,
            "tie_rule_basis": "observed original rank sequence, not points-derived ordering",
            "metric": "official points",
            "response_sha256": snapshot["response_sha256"],
        },
        "ranking": rows,
        "sources": [
            {"url": r["url"], "language": "en", "role": "primary"} for r in rows[:2]
        ]
        + [{"url": url, "language": "en", "role": "primary"}],
        "evidence": [
            {
                "url": r["url"],
                "quote": r["desc"],
                "locator": f"Official MCP results.launches.tagline; date={day}; original rank={r['rank']}; maker wording",
            }
            for r in rows[:2]
        ],
        "verification_status": "verified",
        "tags": ["leaderboard-snapshot", "official-mcp"],
    }
    # Fixed identity constants follow the new service; never preserve old-board IDs.
    return validate_items([item], publication=True)[0]
