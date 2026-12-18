from __future__ import annotations


def normalize_name(value: str) -> str:
    text = (value or "").strip()
    if text.startswith("@"):
        text = text[1:].strip()
    return text


def match_key(value: str) -> str:
    return normalize_name(value).casefold()


def allowed_when_vip_only(item: dict, vips: list[dict], vip_only: bool) -> bool:
    if not vip_only:
        return True
    return find_vip(item, vips) is not None


def find_vip(item: dict, vips: list[dict]) -> dict | None:
    keys = set()
    for field in ("sender_name", "chat_title", "username"):
        key = match_key(str(item.get(field) or ""))
        if key:
            keys.add(key)
    if not keys:
        return None
    for vip in vips:
        if match_key(str(vip.get("name") or "")) in keys:
            return vip
    return None


def seconds_for(item: dict, vips: list[dict], field: str, default: int) -> int:
    vip = find_vip(item, vips)
    if vip is None:
        return default
    return int(vip[field])


def overdue_items(items: list[dict], now: int, default_after: int, vips: list[dict], field: str) -> list[dict]:
    due = []
    for item in items:
        after = seconds_for(item, vips, field, default_after)
        if item["received_at"] <= now - after:
            due.append(item)
    return due
