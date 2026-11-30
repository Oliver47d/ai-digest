"""Bounded, credential-free JSON primitives used by the upstream contract."""
import json


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def items_from(data):
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError("expected IntelItem[] or {items: IntelItem[]}")
    return items
