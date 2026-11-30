"""Single source of truth for identity and contract validation."""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from urllib.parse import unquote, urlsplit, urlunsplit

from .encoding import compact, items_from

VALID_DOMAIN = {"model", "agent", "hardware", "vc", "opinion"}
VALID_STYPE = {"paper", "news", "blog", "release", "social", "benchmark"}
VALID_MEDIUM = {"text", "video", "podcast"}
EXPECT_DOMAINS = ["model", "agent", "hardware", "vc", "opinion"]
ARCHIVED_VALUES = {"已归档", "归档"}
BASE_TOKEN = TABLE_ID = ""  # Legacy imports remain safe; no implicit remote target.
BITABLE_FIELDS = [
    "日期",
    "领域",
    "类型",
    "标题",
    "链接",
    "机构/作者",
    "摘要",
    "关键要点",
    "为何重要",
    "重要性",
    "标签",
    "周次",
    "状态",
    "条目标识",
    "事件标识",
    "修订版本",
    "完整条目JSON",
]
TRACKING = {"fbclid", "gclid", "msclkid", "mc_cid", "mc_eid"}
SCHEMA_VERSION = "2.0"


def unwrap_url(v):
    m = re.fullmatch(r"\[.*?\]\((.*?)\)", str(v or "").strip())
    return m.group(1) if m else str(v or "").strip()


def norm_url(value):
    """Preserve identity query bytes, fragment, path case and trailing slash."""
    u = unwrap_url(value)
    p = urlsplit(u)
    if (
        p.scheme.lower() not in ("http", "https")
        or not p.hostname
        or p.username
        or p.password
    ):
        return u
    host = p.hostname.lower()
    if ":" in host:
        host = "[" + host + "]"
    port = p.port
    if port and not (
        (p.scheme.lower() == "https" and port == 443)
        or (p.scheme.lower() == "http" and port == 80)
    ):
        host += ":" + str(port)
    query = "&".join(
        part
        for part in p.query.split("&")
        if part
        and not (
            unquote(part.split("=", 1)[0]).lower().startswith("utm_")
            or unquote(part.split("=", 1)[0]).lower() in TRACKING
        )
    )
    return urlunsplit((p.scheme.lower(), host, p.path or "/", query, p.fragment))


def norm_title(t):
    return re.sub(r"[^\w一-鿿]", "", str(t or "").lower())


def item_key(url, title):
    return norm_url(url) if url else "title::" + norm_title(title)


def valid_url(u):
    try:
        p = urlsplit(u)
        return (
            p.scheme in ("http", "https")
            and bool(p.hostname)
            and not p.username
            and not p.password
            and not any(c.isspace() for c in u)
            and p.port != 0
        )
    except (ValueError, TypeError):
        return False


def coerce_domain(v):
    if v not in VALID_DOMAIN:
        raise ValueError("invalid domain")
    return v


def coerce_stype(v):
    if v not in VALID_STYPE:
        raise ValueError("invalid source_type")
    return v


def digest(value):
    return hashlib.sha256(compact(value).encode("utf-8")).hexdigest()


def identity(it):
    url = norm_url(it["url"])
    if it.get("ranking") or it.get("source_type") == "benchmark":
        lb = it.get("leaderboard") or {}
        return [
            url,
            lb.get("id", url),
            lb.get("scope", ""),
            lb.get("period", ""),
            it.get("snapshot_at") or it["date"],
        ]
    return [it.get("event_id") or url]


def revision_for(it):
    excluded = {
        "revision",
        "item_id",
        "collected_at",
        "_is_new",
        "_followup",
        "_novelty",
        "review_status",
        "verification_status",
    }
    return digest({k: v for k, v in it.items() if k not in excluded})


def normalize(it):
    out = dict(it)
    out["schema_version"] = SCHEMA_VERSION
    tags = out.get("tags", [])
    out.setdefault(
        "medium",
        "podcast"
        if "podcast" in tags
        else "video"
        if "youtube" in tags or "video" in tags
        else "text",
    )
    out.setdefault("source_language", "unknown")
    out.setdefault(
        "sources",
        [
            {
                "url": out.get("url", ""),
                "language": out["source_language"],
                "role": "primary",
            }
        ],
    )
    out.setdefault("evidence", [])
    out.setdefault("verification_status", "unverified")
    out.setdefault("event_id", "event_" + digest([norm_url(out["url"])])[:24])
    out["item_id"] = "item_" + digest(identity(out))[:24]
    out["revision"] = revision_for(out)
    return out


def issues(it, publication=False):
    errors = []
    for field in ("title", "url", "org_or_author", "summary", "why_it_matters"):
        if not isinstance(it.get(field), str) or not it[field].strip():
            errors.append(field + ": required nonempty string")
    if not valid_url(it.get("url")):
        errors.append("url: invalid public link shape")
    try:
        if date.fromisoformat(it["date"]).isoformat() != it["date"]:
            raise ValueError()
    except (KeyError, ValueError, TypeError):
        errors.append("date: expected YYYY-MM-DD, never guess unknown publication date")
    if it.get("domain") not in VALID_DOMAIN:
        errors.append("domain: invalid enum")
    if it.get("source_type") not in VALID_STYPE:
        errors.append("source_type: invalid enum")
    if type(it.get("importance")) is not int or not 1 <= it["importance"] <= 5:
        errors.append("importance: expected integer 1..5")
    kp = it.get("key_points")
    if (
        not isinstance(kp, list)
        or not 2 <= len(kp) <= 5
        or any(not isinstance(x, str) or not x.strip() for x in kp)
    ):
        errors.append("key_points: expected 2..5 nonempty strings")
    for field in ("event_id", "item_id"):
        if field in it and (not isinstance(it[field], str) or not it[field].strip()):
            errors.append(field + ": expected nonempty string")
    if "leaderboard" in it and not isinstance(it["leaderboard"], dict):
        errors.append("leaderboard: expected object")
    if it.get("verification_status", "unverified") not in (
        "verified",
        "unverified",
        "abstract_only",
    ):
        errors.append("verification_status: invalid")
    tags = it.get("tags", [])
    if not isinstance(tags, list) or any(not isinstance(x, str) for x in tags):
        errors.append("tags: expected string array")
    if it.get("medium", "text") not in VALID_MEDIUM:
        errors.append("medium: invalid enum")
    if it.get("source_language", "unknown") not in (
        "zh",
        "en",
        "mixed",
        "other",
        "unknown",
    ):
        errors.append("source_language: invalid enum")
    if it.get("image_url") and not valid_url(it["image_url"]):
        errors.append("image_url: invalid URL")
    for field in ("published_at", "collected_at", "snapshot_at", "source_updated_at"):
        if it.get(field):
            try:
                dt = datetime.fromisoformat(it[field].replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    raise ValueError()
            except (ValueError, TypeError):
                errors.append(field + ": require timezone-aware ISO datetime")
    rk = it.get("ranking")
    if rk is not None:
        if not isinstance(rk, list):
            errors.append("ranking: expected array")
        else:
            last = 0
            names = set()
            lb = (
                it.get("leaderboard") if isinstance(it.get("leaderboard"), dict) else {}
            )
            tie = lb.get("tie_rule", "none")
            if tie not in ("none", "competition", "dense"):
                errors.append("leaderboard.tie_rule: invalid")
            for index, row in enumerate(rk):
                if not isinstance(row, dict):
                    errors.append("ranking entry: expected object")
                    continue
                rank = row.get("rank")
                allowed = (
                    {index + 1}
                    if tie == "none"
                    else (
                        {last, index + 1} if tie == "competition" else {last, last + 1}
                    )
                )
                if type(rank) is not int or rank < 1 or rank not in allowed:
                    errors.append("ranking: invalid order/tie structure")
                else:
                    last = rank
                if "score" in row and type(row["score"]) not in (int, float, str):
                    errors.append("ranking.score: expected number or string")
                if row.get("image_url") and not valid_url(row["image_url"]):
                    errors.append("ranking.image_url: invalid")
                name = row.get("name")
                if not isinstance(name, str) or not name.strip() or name in names:
                    errors.append("ranking: missing or duplicate name")
                names.add(str(name))
                if not valid_url(row.get("url")):
                    errors.append("ranking.url: required individual link")
            if (
                len(rk) >= 3
                and len({r.get("url") for r in rk if isinstance(r, dict)}) == 1
            ):
                errors.append("ranking: shared placeholder URL")
    for field in ("sources", "evidence"):
        if field in it and (
            not isinstance(it[field], list)
            or any(not isinstance(x, dict) for x in it[field])
        ):
            errors.append(field + ": expected object array")
    for source in (
        it.get("sources", []) if isinstance(it.get("sources", []), list) else []
    ):
        if isinstance(source, dict) and not valid_url(source.get("url")):
            errors.append("sources.url: invalid")
    for ev in (
        it.get("evidence", []) if isinstance(it.get("evidence", []), list) else []
    ):
        if isinstance(ev, dict) and (
            not valid_url(ev.get("url"))
            or not isinstance(ev.get("quote"), str)
            or not ev["quote"].strip()
            or not ev.get("locator")
        ):
            errors.append("evidence: require url, verbatim quote and locator")
    if publication and type(it.get("importance")) is int and it["importance"] >= 4:
        if not it.get("evidence") or it.get("verification_status") != "verified":
            errors.append("high-importance item requires evidence and verified status")
    return errors


def validate_items(data, publication=False):
    arr = items_from(data)
    errors = [
        {"index": i, "errors": issues(it, publication)}
        for i, it in enumerate(arr)
        if issues(it, publication)
    ]
    if errors:
        raise ValueError(compact({"validation_errors": errors}))
    normalized = [normalize(it) for it in arr]
    ids = [it["item_id"] for it in normalized]
    if len(ids) != len(set(ids)):
        raise ValueError(
            "duplicate item identity; merge or use distinct event/snapshot identity"
        )
    return normalized
