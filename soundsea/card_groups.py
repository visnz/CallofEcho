"""Portable character-card families. A group imports as one transaction."""
from __future__ import annotations

import json
import unicodedata

from . import cards, v3

SPEC = "soundsea_card_group"
VERSION = "1.0"
MAX_VERSIONS = 64
MAX_BYTES = 2 * 1024**2


def _canonical(payload):
    lifted = v3.lift_payload(payload)
    # Older Garden imports may have stored an age as a number.
    if type(lifted["age"]) in (int, float):
        lifted["age"] = str(lifted["age"])
    lifted["extensions"] = {**(payload.get("extensions") or {}), **lifted["extensions"]}
    return lifted


def _normalize_name(name):
    return unicodedata.normalize("NFKC", name).strip().casefold()


def roots(conn):
    return [dict(row) for row in conn.execute("""
        SELECT c.card_id,c.name,c.nickname,c.group_name,c.is_private FROM cards c
        JOIN card_versions v ON v.card_id=c.card_id AND v.root_card_id=c.card_id
        WHERE c.deleted_at IS NULL AND c.card_id<>? ORDER BY c.name,c.card_id
    """, (cards.SAMPLE_CARD_ID,))]


def matching_roots(name, available):
    key = _normalize_name(name)
    return [row for row in available if _normalize_name(row["name"]) == key]


def _parse_card(raw, label):
    if not isinstance(raw, dict):
        raise ValueError(f"{label}缺少角色卡对象")
    try:
        if raw.get("spec") == v3.V3_SPEC:
            payload, source_type = v3.parse_v3(raw, "", ""), "v3"
        elif raw.get("spec") == v3.SPEC:
            payload, source_type = v3.parse_framework(raw), "manual"
        elif "spec" not in raw:
            payload, source_type = v3.parse_freeform(raw), "manual"
        else:
            raise ValueError("卡体需使用现有角色卡格式")
        return {"payload": _canonical(payload), "source_type": source_type}
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ValueError(f"{label}：{exc}") from exc


def _ordered_versions(versions):
    by_name = {item["name"]: item for item in versions}
    ordered, seen, visiting = [], set(), set()

    def visit(name):
        if name in visiting:
            raise ValueError(f"版本「{name}」的派生关系形成循环")
        if name in seen:
            return
        item = by_name[name]
        visiting.add(name)
        if item["parent"]:
            if item["parent"] not in by_name:
                raise ValueError(f"版本「{name}」引用了未知父版本")
            visit(item["parent"])
        visiting.remove(name)
        seen.add(name)
        ordered.append(item)

    for name in by_name:
        visit(name)
    return ordered


def parse(raw):
    if raw.get("spec_version") != VERSION:
        raise ValueError(f"卡组 spec_version 需为 {VERSION}")
    main = _parse_card(raw.get("main"), "主卡")
    versions = raw.get("versions")
    if not isinstance(versions, list) or len(versions) > MAX_VERSIONS:
        raise ValueError(f"versions 需为数组，每组最多 {MAX_VERSIONS} 个版本")
    names, entries = set(), []
    for index, version in enumerate(versions, 1):
        if not isinstance(version, dict) or not isinstance(version.get("name"), str):
            raise ValueError(f"第 {index} 个版本缺少名称")
        name = version["name"].strip()
        parent = version.get("parent", "")
        if not name or len(name) > 80 or name == "总卡" or name in names:
            raise ValueError(f"版本名称「{name}」为空、过长、重复或占用保留名称")
        if not isinstance(parent, str):
            raise ValueError(f"版本「{name}」的 parent 需为版本名称")
        names.add(name)
        entries.append({"name": name, "parent": parent.strip(), **_parse_card(version.get("card"), f"「{name}」")})
    _ordered_versions(entries)
    return {"main": main, "versions": entries}


def signature(group):
    # Formatting and wrapper differences do not distinguish already imported content.
    entries = group["versions"]
    body = {"main": group["main"]["payload"],
            "versions": [(entry["name"], entry["parent"], entry["payload"]) for entry in entries]}
    return cards.sha256_bytes(json.dumps(body, ensure_ascii=False, sort_keys=True, allow_nan=False).encode())


def import_group(conn, group, target=None):
    main = group["main"]
    count = 0

    def create(item, label=None, parent=None, position=None):
        nonlocal count
        payload = item["payload"]
        new_id = cards.create_card(
            conn, payload["name"], payload, item["source_type"], payload.get("nickname") or "",
            "卡组导入", commit=False, root_card_id=root_id if label else None, version_name=label,
            parent_card_id=parent, position=position,
        )
        if label and target:
            conn.execute("UPDATE cards SET group_name=?,is_private=? WHERE card_id=?",
                         (root["group_name"], root["is_private"], new_id))
        count += 1
        return new_id

    if target:
        root = cards.get_card(conn, target)
        if not root or root["root_card_id"] != target or target == cards.SAMPLE_CARD_ID:
            raise ValueError("挂接目标已不存在或已不再是可用主卡，请重新预览")
        root_id = target
    else:
        root_id = create(main)

    active = {row["version_name"]: row["card_id"] for row in cards.list_card_versions(conn, root_id)}
    base_position = conn.execute("SELECT max(position) FROM card_versions WHERE root_card_id=?", (root_id,)).fetchone()[0]
    main_id = root_id
    if target and _canonical(root["payload"]) != main["payload"]:
        imported_names = {item["name"] for item in group["versions"]}
        label = "完整卡" if "完整卡" not in imported_names else "导入完整卡"
        while label in imported_names:
            label += "·"
        if label in active:
            existing = cards.get_card(conn, active[label])
            if _canonical(existing["payload"]) != main["payload"]:
                raise ValueError(f"目标已有不同内容的「{label}」，请改选目标或新建主卡")
            main_id = existing["card_id"]
        else:
            base_position += 1
            main_id = create(main, label, root_id, base_position)

    positions = {item["name"]: base_position + index for index, item in enumerate(group["versions"], 1)}
    resolved = {"": main_id}
    for item in _ordered_versions(group["versions"]):
        label = item["name"]
        if label in active:
            existing = cards.get_card(conn, active[label])
            if _canonical(existing["payload"]) != item["payload"]:
                raise ValueError(f"目标已有不同内容的「{label}」，请改名或选择其他目标")
            resolved[label] = existing["card_id"]
        else:
            resolved[label] = create(item, label, resolved[item["parent"]], positions[label])
    return {"card_id": root_id, "count": count}


def export_group(conn, root):
    def body(card):
        payload = _canonical(card["payload"])
        payload["name"] = payload["name"] or card["name"]
        return {"spec": v3.SPEC, "spec_version": v3.SPEC_VERSION, "card": payload}

    rows = cards.list_card_versions(conn, root["card_id"])
    labels = {row["card_id"]: row["version_name"] for row in rows if row["card_id"] != root["card_id"]}
    if len(labels) > MAX_VERSIONS:
        raise ValueError(f"此卡组超过单个 JSON 支持的 {MAX_VERSIONS} 个版本")
    versions = []
    for row in rows:
        card_id = row["card_id"]
        if card_id in labels:
            version = {"name": labels[card_id], "card": body(cards.get_card(conn, card_id))}
            if row["parent_card_id"] in labels:
                version["parent"] = labels[row["parent_card_id"]]
            versions.append(version)
    group = {"spec": SPEC, "spec_version": VERSION, "main": body(root), "versions": versions}
    parse(group)
    return group
