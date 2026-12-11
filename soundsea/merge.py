"""字段合并：把意思相近的字段（如「角色动作」「角色姿势」）并成一个。

字段引用（ref）有两种：
- core:<key>      通用模型的固定字段，例如 core:appearance
- custom:<label>  自定义字段里的某个标签，例如 custom:口头禅

流程：catalog() 列出可合并字段 → plan() 列出受影响的卡与合并预览
→ apply() 写入（每张卡产生一个新版本，可从版本历史回看）。
合并方式 simple 在本地完成；ai 走 ai_merge_values()，目前是占位。
"""
from __future__ import annotations

import copy
import json
import sqlite3

from . import cards

SAMPLE_EXCLUDE = (cards.SAMPLE_CARD_ID,)
MAX_CUSTOM = 12


class MergeError(ValueError):
    """参数不合法，消息可直接展示给用户。"""


class AIMergeNotConfigured(RuntimeError):
    """AI 合并接口尚未接入。"""


def parse_ref(ref: str, labels: dict[str, str]) -> tuple[str, str]:
    kind, _, key = (ref or "").partition(":")
    key = key.strip()
    if kind == "core" and key in labels:
        return kind, key
    if kind == "custom" and key:
        return kind, key
    raise MergeError(f"无法识别的字段: {ref!r}")


def ref_label(ref: str, labels: dict[str, str]) -> str:
    kind, key = parse_ref(ref, labels)
    return labels[key] if kind == "core" else key


def get_value(payload: dict, ref: str, labels: dict[str, str]) -> str:
    kind, key = parse_ref(ref, labels)
    if kind == "core":
        return str(payload.get(key) or "").strip()
    values = [
        str(f.get("value") or "").strip()
        for f in (payload.get("custom_fields") or [])
        if isinstance(f, dict) and str(f.get("label") or "").strip() == key
    ]
    return "\n".join(v for v in values if v)


def _live_cards(conn: sqlite3.Connection) -> list[dict]:
    """未进回收站的卡（样例卡除外），带当前版本内容。"""
    rows = conn.execute(
        "SELECT c.card_id, c.name, r.payload_json FROM cards c"
        " JOIN card_revisions r ON r.card_id = c.card_id AND r.revision = c.current_revision"
        " WHERE c.deleted_at IS NULL AND c.card_id != ? ORDER BY c.name",
        SAMPLE_EXCLUDE,
    ).fetchall()
    out = []
    for r in rows:
        try:
            payload = json.loads(r["payload_json"])
        except ValueError:
            continue
        out.append({"card_id": r["card_id"], "name": r["name"], "payload": payload})
    return out


def catalog(conn: sqlite3.Connection, labels: dict[str, str]) -> list[dict]:
    """可合并字段清单：固定字段 + 各卡里出现过的自定义标签，附使用张数。"""
    live = _live_cards(conn)
    items = []
    for key, label in labels.items():
        n = sum(1 for c in live if get_value(c["payload"], f"core:{key}", labels))
        items.append({"ref": f"core:{key}", "label": label, "kind": "core", "count": n})
    custom: dict[str, int] = {}
    for c in live:
        seen = set()
        for f in c["payload"].get("custom_fields") or []:
            if isinstance(f, dict):
                lab = str(f.get("label") or "").strip()
                if lab and lab not in seen:
                    seen.add(lab)
                    custom[lab] = custom.get(lab, 0) + 1
    for lab, n in sorted(custom.items(), key=lambda kv: (-kv[1], kv[0])):
        items.append({"ref": f"custom:{lab}", "label": lab, "kind": "custom", "count": n})
    return items


def simple_merge(parts: list[tuple[str, str]]) -> str:
    """相同内容只留一份；内容不同则带原字段名分段保留，不丢信息。"""
    uniq: list[tuple[str, str]] = []
    for label, value in parts:
        if value and all(value != v for _, v in uniq):
            uniq.append((label, value))
    if len(uniq) <= 1:
        return uniq[0][1] if uniq else ""
    return "\n".join(f"【{label}】{value}" for label, value in uniq)


def _check(sources: list[str], target: str, labels: dict[str, str]) -> tuple[list[str], str]:
    refs = list(dict.fromkeys(sources))
    for ref in refs:
        parse_ref(ref, labels)
    if len(refs) < 2:
        raise MergeError("至少选择两个字段才能合并")
    if target not in refs:
        raise MergeError("保留的字段必须在所选字段之内")
    return refs, target


def plan(conn: sqlite3.Connection, labels: dict[str, str],
         sources: list[str], target: str) -> list[dict]:
    """受影响的卡：至少有一个所选字段有内容。附带本地简单合并的结果。"""
    refs, target = _check(sources, target, labels)
    items = []
    for c in _live_cards(conn):
        parts = [(ref_label(r, labels), get_value(c["payload"], r, labels)) for r in refs]
        parts = [(lab, v) for lab, v in parts if v]
        if not parts:
            continue
        current = get_value(c["payload"], target, labels)
        merged = simple_merge(parts)
        items.append({
            "card_id": c["card_id"], "name": c["name"], "parts": parts,
            "merged": merged, "current": current,
            "changed": merged != current or len(parts) > 1 or parts[0][0] != ref_label(target, labels),
        })
    return items


def ai_merge_values(items: list[dict], target_label: str) -> dict[str, str]:
    """AI 合并入口（占位）。

    以后在这里接 API：入参 items 的每项含 card_id、name、parts（[(字段名, 内容)]），
    返回 {card_id: 合并后的文本}。未接入时抛 AIMergeNotConfigured。
    """
    raise AIMergeNotConfigured("AI 合并接口还没接入。请先用「简单合并」，或等接口接好后再试。")


def _apply_to_payload(payload: dict, refs: list[str], target: str, merged: str,
                      labels: dict[str, str]) -> dict:
    out = copy.deepcopy(payload)
    custom_sources = {parse_ref(r, labels)[1] for r in refs if r.startswith("custom:")}
    customs = [
        f for f in (out.get("custom_fields") or [])
        if not (isinstance(f, dict) and str(f.get("label") or "").strip() in custom_sources)
    ]
    for r in refs:
        kind, key = parse_ref(r, labels)
        if kind == "core":
            out[key] = ""
    kind, key = parse_ref(target, labels)
    if kind == "core":
        out[key] = merged
    else:
        customs.append({"label": key, "value": merged})
    if len(customs) > MAX_CUSTOM:
        raise MergeError(f"自定义字段超过 {MAX_CUSTOM} 项上限")
    out["custom_fields"] = customs
    return out


def apply(conn: sqlite3.Connection, labels: dict[str, str], sources: list[str],
          target: str, mode: str, card_ids: list[str] | None = None) -> dict:
    """执行合并。每张卡写一个新版本。先全部算好再写，任何一张不合法就整体不写。"""
    refs, target = _check(sources, target, labels)
    if mode not in ("simple", "ai"):
        raise MergeError(f"未知合并方式: {mode}")
    items = plan(conn, labels, refs, target)
    if card_ids is not None:
        wanted = set(card_ids)
        items = [i for i in items if i["card_id"] in wanted]
    if not items:
        raise MergeError("没有需要合并的卡")
    if mode == "ai":
        merged_map = ai_merge_values(items, ref_label(target, labels))
    else:
        merged_map = {i["card_id"]: i["merged"] for i in items}

    by_id = {c["card_id"]: c for c in _live_cards(conn)}
    new_payloads = {}
    for i in items:
        merged = str(merged_map.get(i["card_id"], i["merged"]))
        new_payloads[i["card_id"]] = _apply_to_payload(
            by_id[i["card_id"]]["payload"], refs, target, merged, labels)

    note = "合并字段：" + " + ".join(ref_label(r, labels) for r in refs) + " → " + ref_label(target, labels)
    for card_id, payload in new_payloads.items():
        cards.update_card(conn, card_id, payload,
                          payload.get("name") or "未命名", payload.get("nickname") or "", note)
    return {"updated": len(new_payloads), "note": note}
