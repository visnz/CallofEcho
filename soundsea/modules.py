"""Garden 模组（garden_module）导入：模组入库 + 内嵌角色卡映射（design-v1 §3.1）。"""
from __future__ import annotations

import json
import sqlite3

from . import cards as cards_mod

FORMAT = "garden_module"


def parse_module(raw: dict) -> dict:
    """校验并返回规范化结构。不符合 garden_module 即报错。"""
    if raw.get("format") != FORMAT:
        raise ValueError(f"不支持的 format: {raw.get('format')!r}，需要 {FORMAT}")
    module = raw.get("module")
    if not isinstance(module, dict) or not isinstance(module.get("manifest"), dict):
        raise ValueError("缺少 module.manifest")
    manifest = module["manifest"]
    if not manifest.get("mod_id") or not manifest.get("name"):
        raise ValueError("manifest 缺少 mod_id 或 name")
    return raw


def garden_card_to_payload(template: dict) -> dict:
    """Garden 角色模板 → 站内通用 payload（soundsea_card 字段提升到顶层）。"""
    from .v3 import empty_payload

    payload = empty_payload()
    payload["name"] = template.get("name", "") or ""
    payload["nickname"] = template.get("nickname", "") or ""
    payload["species"] = template.get("species", "") or ""
    payload["identity"] = template.get("identity", "") or ""
    payload["background"] = template.get("background", "") or ""
    payload["personality"] = template.get("core_personality", "") or ""
    appearance = template.get("appearance")
    payload["appearance"] = (
        appearance.get("description", "") if isinstance(appearance, dict) else (appearance or "")
    )
    payload["speech_style"] = template.get("speech_style", "") or ""
    payload["player_relationship"] = template.get("player_relationship", "") or ""
    payload["player_address"] = template.get("player_address", "") or ""
    payload["player_calls_character"] = template.get("player_calls_character", "") or ""
    pf = template.get("public_profile") or {}
    payload["gender"] = pf.get("gender", "") or ""
    if template.get("life_form"):
        payload["life_form"] = template["life_form"]
    return payload


def card_marker(template: dict) -> dict:
    """模组卡标记，用于同模组重复导入时识别既有卡。"""
    return {"garden_card_id": template.get("card_id", "")}


def module_exists(conn: sqlite3.Connection, mod_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM modules WHERE module_id=?", (mod_id,)).fetchone()
    return dict(row) if row else None


def find_card_by_marker(conn: sqlite3.Connection, garden_card_id: str) -> str | None:
    for r in conn.execute(
        "SELECT card_id, payload_json FROM card_revisions WHERE payload_json LIKE ?",
        (f"%{garden_card_id}%",),
    ).fetchall():
        payload = json.loads(r["payload_json"])
        ext = (payload.get("extensions") or {}).get("garden_module") or {}
        if ext.get("garden_card_id") == garden_card_id:
            return r["card_id"]
    return None


def import_module(conn: sqlite3.Connection, raw: dict) -> dict:
    """导入模组：模组存原始内容与版本，内嵌角色卡映射入库（不重复建卡）。"""
    raw = parse_module(raw)
    module = raw["module"]
    manifest = module["manifest"]
    mod_id = manifest["mod_id"]
    now = cards_mod.utcnow()

    existing = module_exists(conn, mod_id)
    if existing:
        rev = existing["current_revision"] + 1
        conn.execute(
            "INSERT INTO module_revisions(module_id, revision, payload_json, created_at)"
            " VALUES (?,?,?,?)",
            (mod_id, rev, json.dumps(raw, ensure_ascii=False), now),
        )
        conn.execute(
            "UPDATE modules SET current_revision=?, updated_at=? WHERE module_id=?",
            (rev, now, mod_id),
        )
    else:
        conn.execute(
            "INSERT INTO modules(module_id, name, current_revision, created_at, updated_at)"
            " VALUES (?,?,1,?,?)",
            (mod_id, manifest["name"], now, now),
        )
        conn.execute(
            "INSERT INTO module_revisions(module_id, revision, payload_json, created_at)"
            " VALUES (?,?,?,?)",
            (mod_id, 1, json.dumps(raw, ensure_ascii=False), now),
        )

    # 内嵌角色卡：按 garden_card_id 标记去重，已有则跳过
    created, skipped = [], []
    for garden_card_id, wrapper in (raw.get("cards") or {}).items():
        template = wrapper.get("template") or {}
        if find_card_by_marker(conn, garden_card_id):
            skipped.append(template.get("name", garden_card_id))
            continue
        payload = garden_card_to_payload(template)
        payload["extensions"]["garden_module"] = {
            "module_id": mod_id, "garden_card_id": garden_card_id,
        }
        card_id = cards_mod.create_card(
            conn, payload.get("name") or garden_card_id, payload, "module",
            payload.get("nickname") or "", f"随模组「{manifest['name']}」导入",
        )
        created.append({"card_id": card_id, "name": payload.get("name")})
    conn.commit()
    return {
        "module_id": mod_id,
        "name": manifest["name"],
        "revision": (existing["current_revision"] + 1) if existing else 1,
        "created_cards": created,
        "skipped_cards": skipped,
    }


def update_module(conn: sqlite3.Connection, mod_id: str, raw: dict) -> int:
    """编辑模组（页面字段或 JSON 源码），校验后产生新 module revision。"""
    raw = parse_module(raw)
    existing = module_exists(conn, mod_id)
    if existing is None:
        raise KeyError(f"模组不存在: {mod_id}")
    manifest = raw["module"]["manifest"]
    if manifest["mod_id"] != mod_id:
        raise ValueError("manifest.mod_id 与当前模组不一致")
    rev = existing["current_revision"] + 1
    now = cards_mod.utcnow()
    conn.execute(
        "INSERT INTO module_revisions(module_id, revision, payload_json, created_at)"
        " VALUES (?,?,?,?)",
        (mod_id, rev, json.dumps(raw, ensure_ascii=False), now),
    )
    conn.execute(
        "UPDATE modules SET name=?, current_revision=?, updated_at=? WHERE module_id=?",
        (manifest["name"], rev, now, mod_id),
    )
    conn.commit()
    return rev


def delete_module(conn: sqlite3.Connection, mod_id: str) -> None:
    """删除模组本体与全部 revision；随模组导入的角色卡保留。"""
    conn.execute("DELETE FROM module_revisions WHERE module_id=?", (mod_id,))
    conn.execute("DELETE FROM modules WHERE module_id=?", (mod_id,))
    conn.commit()


def list_module_revisions(conn: sqlite3.Connection, mod_id: str) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT revision, created_at FROM module_revisions WHERE module_id=? ORDER BY revision DESC",
            (mod_id,),
        ).fetchall()
    ]


def get_module(conn: sqlite3.Connection, mod_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM modules WHERE module_id=?", (mod_id,)).fetchone()
    if row is None:
        return None
    rev = conn.execute(
        "SELECT payload_json FROM module_revisions WHERE module_id=? AND revision=?",
        (mod_id, row["current_revision"]),
    ).fetchone()
    out = dict(row)
    out["raw"] = json.loads(rev["payload_json"]) if rev else {}
    return out


def list_modules(conn: sqlite3.Connection) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute("SELECT * FROM modules ORDER BY updated_at DESC").fetchall()
    ]
