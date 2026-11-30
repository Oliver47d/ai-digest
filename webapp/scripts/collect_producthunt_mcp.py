"""Read the official Product Hunt MCP daily leaderboard, without account access.

Uses MCP initialize -> initialized -> tools/list -> tools/call over HTTPS.
No browser, OAuth token, API key, user identity, or mutation tools are used.
A hidden rank is never replaced with a list index or a zero score.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

ENDPOINT = "https://mcp.producthunt.com/mcp"
TOOL = "get_product_leaderboard"
PROTOCOL = "2025-11-25"
MAX_BYTES = 4_000_000
MAX_PRODUCTS = 100


class CollectionError(Exception):
    """A classified, credential-free source failure."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward a protocol session header to another origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise CollectionError("redirect_refused", f"Unexpected HTTP redirect {code}")


def parse_rpc(body: bytes, content_type: str, expected_id: int) -> dict[str, Any]:
    text = body.decode("utf-8")
    if "text/event-stream" not in content_type:
        result = json.loads(text)
        if isinstance(result, dict) and result.get("id") == expected_id:
            return result
        raise CollectionError("invalid_rpc", "Response id does not match request")
    for event in re.split(r"\r?\n\r?\n", text):
        data = "\n".join(
            line[5:].lstrip() for line in event.splitlines() if line.startswith("data:")
        )
        if not data:
            continue
        value = json.loads(data)
        if isinstance(value, dict) and value.get("id") == expected_id:
            return value
    raise CollectionError(
        "invalid_rpc", "SSE response did not contain the requested id"
    )


class PublicMCP:
    """Protocol session in memory only; exclusively public read operations."""

    def __init__(self, timeout: int = 25):
        self.timeout = timeout
        self.deadline = time.monotonic() + 110
        self.session: str | None = None
        self.protocol: str | None = None
        self.request_id = 0
        self.opener = urllib.request.build_opener(NoRedirect())
        self.tool: dict[str, Any] | None = None
        self.server: dict[str, Any] | None = None

    def post(self, message: dict[str, Any], *, notification: bool = False) -> Any:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "AI-Intel-Public-MCP/1.0 (non-commercial research)",
        }
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        if self.protocol:
            headers["MCP-Protocol-Version"] = self.protocol
        req = urllib.request.Request(
            ENDPOINT,
            data=json.dumps(message, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        for attempt in range(3):
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise CollectionError(
                    "time_budget", "110-second collection budget exceeded"
                )
            try:
                with self.opener.open(
                    req, timeout=min(self.timeout, remaining)
                ) as resp:
                    new_session = resp.headers.get("Mcp-Session-Id")
                    if new_session:
                        self.session = new_session  # Never emitted or persisted.
                    body = resp.read(MAX_BYTES + 1)
                    if len(body) > MAX_BYTES:
                        raise CollectionError(
                            "response_too_large", "MCP response exceeds byte budget"
                        )
                    if notification:
                        return None
                    return parse_rpc(
                        body, resp.headers.get("Content-Type", ""), message["id"]
                    )
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403):
                    raise CollectionError(
                        "restricted",
                        f"HTTP {exc.code}: public MCP access requires authorization",
                    ) from None
                if exc.code == 429:
                    raise CollectionError(
                        "rate_limited", "HTTP 429: stop until a later run"
                    ) from None
                if exc.code not in (500, 502, 503, 504) or attempt == 2:
                    raise CollectionError("http_error", f"HTTP {exc.code}") from None
            except (urllib.error.URLError, TimeoutError):
                if attempt == 2:
                    raise CollectionError(
                        "network_error", "MCP request failed after two retries"
                    ) from None
            time.sleep(attempt + 1)
        raise CollectionError("network_error", "MCP transport failed")

    def rpc(self, method: str, params: dict[str, Any]) -> Any:
        self.request_id += 1
        value = self.post(
            {
                "jsonrpc": "2.0",
                "id": self.request_id,
                "method": method,
                "params": params,
            }
        )
        if "error" in value:
            error = value["error"]
            raise CollectionError("rpc_error", f"JSON-RPC error {error.get('code')}")
        if "result" not in value:
            raise CollectionError("invalid_rpc", "Missing JSON-RPC result")
        return value["result"]

    def connect(self) -> None:
        result = self.rpc(
            "initialize",
            {
                "protocolVersion": PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "ai-intel-public-reader", "version": "1.0.0"},
            },
        )
        self.protocol = result["protocolVersion"]
        self.server = {
            key: result.get("serverInfo", {}).get(key)
            for key in ("name", "version", "websiteUrl")
        }
        self.post(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}, notification=True
        )
        tools: list[dict[str, Any]] = []
        cursor = None
        for _ in range(4):
            page = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(page.get("tools", []))
            cursor = page.get("nextCursor")
            if not cursor:
                break
        self.tool = next((tool for tool in tools if tool.get("name") == TOOL), None)
        if not self.tool:
            raise CollectionError(
                "schema_changed", "Official leaderboard tool not found"
            )
        props = self.tool.get("inputSchema", {}).get("properties", {})
        if not {"date", "limit", "cursor"} <= set(props):
            raise CollectionError(
                "schema_changed", "Required date/limit/cursor inputs are missing"
            )
        if props["limit"].get("maximum", 0) < 25:
            raise CollectionError(
                "schema_changed", "Official page size changed; review adapter"
            )

    def leaderboard(self, day: str, cursor: str | None = None) -> dict[str, Any]:
        args: dict[str, Any] = {"date": day, "limit": 25}
        if cursor:
            args["cursor"] = cursor
        result = self.rpc("tools/call", {"name": TOOL, "arguments": args})
        if result.get("isError"):
            raise CollectionError("tool_error", "Official MCP reported a tool error")
        value = result.get("structuredContent")
        if value is None:
            texts = [
                entry["text"]
                for entry in result.get("content", [])
                if entry.get("type") == "text"
            ]
            value = next(
                (json.loads(text) for text in texts if text.strip().startswith("{")),
                None,
            )
        if not isinstance(value, dict) or value.get("status") != "ok":
            error = (value or {}).get("error", {})
            code = error.get("code", "invalid_tool_result")
            # Only known, source-defined codes; never serialize arbitrary error text.
            raise CollectionError(
                code, f"Official leaderboard status is not ok ({code})"
            )
        return value["data"]


def public_url(value: Any) -> bool:
    if not isinstance(value, str) or any(char.isspace() for char in value):
        return False
    parsed = urlsplit(value)
    return (
        parsed.scheme == "https"
        and bool(parsed.hostname)
        and not parsed.username
        and not parsed.password
    )


def observed_tie_rule(rows: list[dict[str, Any]]) -> str | None:
    """Validate observed ranks without sorting, filling gaps, or merging ties."""
    ranks = [row["rank"] for row in rows]
    if any(type(rank) is not int or rank < 1 for rank in ranks):
        return None
    if ranks == list(range(1, len(rows) + 1)):
        return "none"
    for index in range(1, len(rows)):
        if (
            ranks[index] == ranks[index - 1]
            and rows[index]["score"] != rows[index - 1]["score"]
        ):
            return None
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
    return None


def summarize(day: str, pages: list[dict[str, Any]]) -> dict[str, Any]:
    """Fail closed on date drift, duplicate pages, missing rank, or truncation."""
    products: list[dict[str, Any]] = []
    for page in pages:
        period = page.get("period", {})
        if any(
            period.get(field) != day
            for field in ("date", "launched_after", "launched_before")
        ):
            raise CollectionError(
                "date_mismatch", "MCP period is not the requested Pacific day"
            )
        if (
            not isinstance(page.get("results"), list)
            or type(page.get("has_more")) is not bool
        ):
            raise CollectionError("invalid_tool_result", "Missing results/has_more")
        products.extend(page["results"])
    if len({product.get("url") for product in products}) != len(products):
        raise CollectionError(
            "duplicate_page", "Duplicate product across pages; no merge or reordering"
        )
    incomplete = bool(pages[-1]["has_more"])
    hidden_until: set[str] = set()
    rows = []
    for product in products:
        if not public_url(product.get("url")):
            raise CollectionError(
                "invalid_url", "Missing canonical public product link"
            )
        launches = [
            launch
            for launch in product.get("launches", [])
            if str(launch.get("launched_at", ""))[:10] == day
        ]
        if len(launches) != 1:
            raise CollectionError(
                "ambiguous_launch", "Product does not have one launch on requested day"
            )
        launch = launches[0]
        if (
            not public_url(launch.get("url"))
            or not launch.get("name")
            or not launch.get("tagline")
        ):
            raise CollectionError(
                "invalid_launch", "Missing launch name, link, or original tagline"
            )
        hidden = launch.get("scores_hidden_until")
        if hidden:
            hidden_until.add(hidden)
        rank, points = launch.get("rank"), launch.get("points")
        if rank is not None and (type(rank) is not int or rank < 1):
            raise CollectionError(
                "invalid_rank", "Official rank is not a positive integer"
            )
        if points is not None and (type(points) is not int or points < 0):
            raise CollectionError(
                "invalid_points", "Official points is not a nonnegative integer"
            )
        rows.append(
            {
                "name": launch["name"],
                "url": launch["url"],
                "product_url": product["url"],
                "desc": launch["tagline"],
                "rank": rank,
                "score": points,
                "unit": "官方 points",
                "scores_hidden_until": hidden,
            }
        )
    if hidden_until or any(row["rank"] is None or row["score"] is None for row in rows):
        state, eligible = (
            "scores_hidden" if hidden_until else "ranking_unavailable",
            False,
        )
    elif incomplete:
        state, eligible = "partial_cap_reached", False
    elif not rows:
        state, eligible = "success_empty", False
    elif observed_tie_rule(rows) is None:
        state, eligible = "rank_structure_requires_review", False
    else:
        state, eligible = "success_new", True
    return {
        "observed_tie_rule": observed_tie_rule(rows) if eligible else None,
        "date": day,
        "timezone": "America/Los_Angeles",
        "count": len(rows),
        "page_count": len(pages),
        "complete_within_api_cap": not incomplete,
        "api_product_cap": MAX_PRODUCTS,
        "state": state,
        "eligible_for_ranked_publication": eligible,
        "scores_hidden_until": sorted(hidden_until),
        "rows": rows,
    }


def collect(day: str) -> dict[str, Any]:
    client = PublicMCP()
    client.connect()
    pages, seen, cursor = [], set(), None
    for _ in range(4):
        page = client.leaderboard(day, cursor)
        pages.append(page)
        if not page["has_more"]:
            break
        cursor = page.get("next_cursor")
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            raise CollectionError("invalid_cursor", "Missing or repeated next_cursor")
        seen.add(cursor)
    summary = summarize(day, pages)
    serialized = json.dumps(
        pages, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return {
        "source_url": ENDPOINT,
        "tool_name": TOOL,
        "read_only": True,
        "authentication": "public_no_credentials",
        "noncommercial": True,
        "snapshot_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(
            timespec="seconds"
        ),
        "protocol": client.protocol,
        "server": client.server,
        "tool_contract": client.tool,
        "response_sha256": hashlib.sha256(serialized.encode()).hexdigest(),
        "summary": summary,
        "pages": pages,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", help="YYYY-MM-DD, defaults to current Pacific day")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    day = args.date or datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    if date.fromisoformat(day).isoformat() != day:
        parser.error("date must be YYYY-MM-DD")
    output = Path(args.out).resolve()
    if not output.parent.is_dir():
        parser.error("output parent directory must already exist")
    if output.exists():
        parser.error(
            "refusing to overwrite a saved source snapshot; choose a new output filename"
        )
    try:
        result = collect(day)
        exit_code = 0 if result["summary"]["eligible_for_ranked_publication"] else 3
    except (CollectionError, ValueError, KeyError, TypeError) as exc:
        result = {
            "source_url": ENDPOINT,
            "tool_name": TOOL,
            "date": day,
            "snapshot_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(
                timespec="seconds"
            ),
            "read_only": True,
            "noncommercial": True,
            "state": getattr(exc, "code", "invalid_response"),
            "error": str(exc)
            if isinstance(exc, CollectionError)
            else type(exc).__name__,
        }
        exit_code = 2
    output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "out": str(output),
                **{
                    key: value
                    for key, value in result.get("summary", {}).items()
                    if key != "rows"
                },
                "error": result.get("error"),
            },
            ensure_ascii=False,
        )
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
