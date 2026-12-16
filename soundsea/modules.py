"""Garden 模组（garden_module）导入：模组入库 + 内嵌角色卡映射（design-v1 §3.1）。"""
from __future__ import annotations

import json
import hashlib
import sqlite3
from pathlib import Path

from . import cards as cards_mod

FORMAT = "garden_module"
SAMPLE_MODULE_ID = "module-sample"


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


# 通用模型里没有对应字段的 Garden 专属字段：原样保留在 extensions，
# 导出回 garden_module 时还原，避免往返丢失。
GARDEN_TEMPLATE_EXTRA_KEYS = [
    "schema_version", "aliases", "life_form_id", "values", "temperament",
    "interests_and_abilities", "routine", "initiative", "independence",
    "companionship_preference", "npc_relationships", "private_seeds",
    "world_adaptation",
]


def garden_card_to_payload(template: dict) -> dict:
    """Garden 角色模板 → 站内通用 payload（soundsea_card 字段提升到顶层）。"""
    from .v3 import empty_payload

    payload = empty_payload()
    payload["name"] = template.get("name", "") or ""
    payload["nickname"] = template.get("nickname", "") or ""
    payload["species"] = template.get("species", "") or ""
    payload["identity"] = template.get("identity", "") or ""
    payload["age"] = template.get("age") if template.get("age") is not None else ""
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
    payload["friendship_response"] = template.get("friendship_response", "") or ""
    payload["intimacy_response"] = template.get("intimacy_response", "") or ""
    pf = template.get("public_profile") or {}
    payload["gender"] = pf.get("gender", "") or ""
    if template.get("life_form"):
        payload["life_form"] = template["life_form"]
    extra = {k: template[k] for k in GARDEN_TEMPLATE_EXTRA_KEYS if k in template}
    reference_assets = isinstance(appearance, dict) and appearance.get("reference_assets")
    if reference_assets:
        extra["appearance_reference_assets"] = appearance["reference_assets"]
    if extra:
        payload["extensions"]["garden_module"] = {"template_extra": extra}
    return payload


def payload_to_garden_template(payload: dict, card_id: str) -> dict:
    """站内通用 payload → Garden 角色模板（garden_module 导出用）。
    是 garden_card_to_payload 的逆映射：读回 template_extra 还原专属字段。"""
    extra = dict(
        ((payload.get("extensions") or {}).get("garden_module") or {}).get("template_extra") or {}
    )
    reference_assets = extra.pop("appearance_reference_assets", [])
    template = {
        "schema_version": extra.pop("schema_version", "0.1"),
        "card_id": card_id,
        "name": payload.get("name", "") or "",
        "species": payload.get("species", "") or "",
        "identity": payload.get("identity", "") or "",
        "age": payload.get("age") or None,
        "background": payload.get("background", "") or "",
        "core_personality": payload.get("personality", "") or "",
        "appearance": {
            "description": payload.get("appearance", "") or "",
            "reference_assets": reference_assets,
        },
        "nickname": payload.get("nickname", "") or "",
        "public_profile": {"gender": payload.get("gender", "") or ""},
        "player_address": payload.get("player_address", "") or "",
        "player_calls_character": payload.get("player_calls_character", "") or "",
        "player_relationship": payload.get("player_relationship", "") or "",
        "speech_style": payload.get("speech_style", "") or "",
    }
    for key in ("friendship_response", "intimacy_response"):
        if payload.get(key):
            template[key] = payload[key]
    if payload.get("life_form"):
        template["life_form"] = payload["life_form"]
    template.update(extra)
    return template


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


def import_module(conn: sqlite3.Connection, raw: dict, *, commit: bool = True) -> dict:
    """导入模组：内嵌角色卡先入人设库（按 garden_card_id 标记去重），
    模组存的是对库内卡的引用（cast[].card_id 改写成站内 card_id），
    不再把角色卡原样复制存进模组，编辑库内卡会在下次导出时体现。"""
    raw = parse_module(raw)
    module = raw["module"]
    manifest = module["manifest"]
    mod_id = manifest["mod_id"]
    now = cards_mod.utcnow()

    # 内嵌角色卡：按 garden_card_id 标记去重，已有则复用，不新建
    created, skipped = [], []
    garden_id_to_card_id: dict[str, str] = {}
    for garden_card_id, wrapper in (raw.get("cards") or {}).items():
        template = wrapper.get("template") or {}
        existing_card_id = find_card_by_marker(conn, garden_card_id)
        if existing_card_id:
            garden_id_to_card_id[garden_card_id] = existing_card_id
            skipped.append(template.get("name", garden_card_id))
            continue
        payload = garden_card_to_payload(template)
        payload["extensions"]["garden_module"] = {
            **(payload["extensions"].get("garden_module") or {}),
            "module_id": mod_id, "garden_card_id": garden_card_id,
        }
        card_id = cards_mod.create_card(
            conn, payload.get("name") or garden_card_id, payload, "module",
            payload.get("nickname") or "", f"随模组「{manifest['name']}」导入",
        )
        garden_id_to_card_id[garden_card_id] = card_id
        created.append({"card_id": card_id, "name": payload.get("name")})

    # cast 改写成库内引用；不再在模组存储里保留内嵌的 cards 原始模板
    cast = raw.get("cast") or []
    for slot in cast:
        gid = slot.get("card_id")
        if gid in garden_id_to_card_id:
            slot["card_id"] = garden_id_to_card_id[gid]
    raw = {**raw, "cast": cast}
    raw.pop("cards", None)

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
    if commit:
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


def ensure_sample_module(conn: sqlite3.Connection, raw: dict) -> bool:
    """首次初始化只读范例模组；已有内容保持用户可能做过的调整。"""
    if module_exists(conn, SAMPLE_MODULE_ID):
        return False
    sample = parse_module(raw)
    manifest = sample["module"]["manifest"]
    now = cards_mod.utcnow()
    conn.execute(
        "INSERT INTO modules(module_id, name, current_revision, created_at, updated_at)"
        " VALUES (?,?,1,?,?)",
        (SAMPLE_MODULE_ID, manifest["name"], now, now),
    )
    conn.execute(
        "INSERT INTO module_revisions(module_id, revision, payload_json, created_at)"
        " VALUES (?,?,?,?)",
        (SAMPLE_MODULE_ID, 1, json.dumps(sample, ensure_ascii=False), now),
    )
    conn.commit()
    return True


def clone_module(conn: sqlite3.Connection, assets_dir: Path, mod_id: str) -> str:
    """复制模组及其视觉图，生成新的站内 ID 和首个修订版本。"""
    source = get_module(conn, mod_id)
    if source is None:
        raise KeyError(f"模组不存在: {mod_id}")
    raw = source["raw"]
    manifest = raw["module"]["manifest"]
    new_module_id = cards_mod.new_id("module")
    manifest["mod_id"] = new_module_id
    manifest["name"] = f"{manifest.get('name') or source['name']}（副本）"
    now = cards_mod.utcnow()
    written: list[Path] = []
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO modules(module_id, name, current_revision, is_private, created_at, updated_at)"
            " VALUES (?,?,1,0,?,?)",
            (new_module_id, manifest["name"], now, now),
        )
        conn.execute(
            "INSERT INTO module_revisions(module_id, revision, payload_json, created_at)"
            " VALUES (?,?,?,?)",
            (new_module_id, 1, json.dumps(raw, ensure_ascii=False), now),
        )
        for asset in list_module_assets(conn, mod_id).values():
            source_path = assets_dir / asset["rel_path"]
            if not source_path.is_file():
                continue
            asset_id = cards_mod.new_id("module-image")
            rel_path = f"modules/{asset_id}{source_path.suffix}"
            destination = assets_dir / rel_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            data = source_path.read_bytes()
            destination.write_bytes(data)
            written.append(destination)
            conn.execute(
                "INSERT INTO module_assets(asset_id, module_id, kind, mime, bytes, sha256, rel_path, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (asset_id, new_module_id, asset["kind"], asset["mime"], len(data),
                 hashlib.sha256(data).hexdigest(), rel_path, now),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        for path in written:
            path.unlink(missing_ok=True)
        raise
    return new_module_id


def list_module_assets(conn: sqlite3.Connection, mod_id: str) -> dict[str, dict]:
    rows = conn.execute(
        "SELECT * FROM module_assets WHERE module_id=? ORDER BY rowid", (mod_id,)
    ).fetchall()
    return {row["kind"]: dict(row) for row in rows}


def get_module_asset(conn: sqlite3.Connection, asset_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM module_assets WHERE asset_id=?", (asset_id,)).fetchone()
    return dict(row) if row else None


def save_module_asset(conn: sqlite3.Connection, assets_dir: Path, mod_id: str,
                      kind: str, data: bytes, *, create_only: bool = False) -> str:
    """保存或替换模组的固定图片或自定义图片，校验图片内容并在提交后清理旧文件。"""
    from .library import image_type

    if mod_id == SAMPLE_MODULE_ID:
        raise ValueError("请先克隆范例模组")
    if kind.startswith("custom:"):
        label = kind[7:]
        if (not label.strip() or len(label) > 40 or label in ("视觉图", "模组封面图")
                or any(c in "/\\" or not c.isprintable() for c in label)):
            raise ValueError("请使用不重复的图片名称，最多 40 字，不含斜杠")
    elif kind not in ("visual", "cover"):
        raise ValueError("未知的模组图片类型")
    if len(data) > 8 * 1024 * 1024:
        raise ValueError("模组图片不能超过 8 MiB")
    mime, extension = image_type(data)
    asset_id = cards_mod.new_id("module-image")
    rel_path = f"modules/{asset_id}.{extension}"
    destination = assets_dir / rel_path
    destination.parent.mkdir(parents=True, exist_ok=True)
    old_path = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        if not module_exists(conn, mod_id):
            raise LookupError("模组不存在")
        existing = conn.execute(
            "SELECT asset_id, rel_path FROM module_assets WHERE module_id=? AND kind=?",
            (mod_id, kind),
        ).fetchone()
        if existing and create_only:
            raise ValueError("已有同名词条，请在原位置替换图片")
        destination.write_bytes(data)
        if existing:
            old_path = assets_dir / existing["rel_path"]
            conn.execute(
                "UPDATE module_assets SET asset_id=?, mime=?, bytes=?, sha256=?, rel_path=?, created_at=?"
                " WHERE module_id=? AND kind=?",
                (asset_id, mime, len(data), hashlib.sha256(data).hexdigest(), rel_path,
                 cards_mod.utcnow(), mod_id, kind),
            )
        else:
            conn.execute(
                "INSERT INTO module_assets(asset_id, module_id, kind, mime, bytes, sha256, rel_path, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (asset_id, mod_id, kind, mime, len(data), hashlib.sha256(data).hexdigest(),
                 rel_path, cards_mod.utcnow()),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        destination.unlink(missing_ok=True)
        raise
    if old_path:
        old_path.unlink(missing_ok=True)
    return asset_id


def delete_module_asset(conn: sqlite3.Connection, assets_dir: Path,
                        mod_id: str, asset_id: str) -> bool:
    asset = get_module_asset(conn, asset_id)
    if asset is None or asset["module_id"] != mod_id:
        return False
    conn.execute("DELETE FROM module_assets WHERE asset_id=?", (asset_id,))
    conn.commit()
    (assets_dir / asset["rel_path"]).unlink(missing_ok=True)
    return True


def delete_module(conn: sqlite3.Connection, assets_dir: Path, mod_id: str) -> None:
    """删除模组本体与全部 revision；随模组导入的角色卡保留。"""
    if mod_id == SAMPLE_MODULE_ID:
        raise ValueError("范例模组不能删除")
    assets = list_module_assets(conn, mod_id)
    try:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM saves WHERE module_id=?", (mod_id,)).fetchone():
            raise ValueError("仍有存档引用此模组")
        conn.execute("DELETE FROM module_revisions WHERE module_id=?", (mod_id,))
        conn.execute("DELETE FROM attachments WHERE owner_type='module' AND owner_id=?", (mod_id,))
        conn.execute("DELETE FROM modules WHERE module_id=?", (mod_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    for asset in assets.values():
        (assets_dir / asset["rel_path"]).unlink(missing_ok=True)


def set_private(conn: sqlite3.Connection, mod_id: str, private: bool) -> None:
    conn.execute(
        "UPDATE modules SET is_private=?, updated_at=? WHERE module_id=?",
        (int(private), cards_mod.utcnow(), mod_id),
    )
    conn.commit()


def list_module_revisions(conn: sqlite3.Connection, mod_id: str) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT revision, created_at FROM module_revisions WHERE module_id=? ORDER BY revision DESC",
            (mod_id,),
        ).fetchall()
    ]


def build_export(conn: sqlite3.Connection, module: dict) -> dict:
    """模组导出：从人设库取每张引用卡的当前版本重建 cards{}，而不是
    返回导入时留下的旧副本——库里改过的卡，导出时会带着最新内容走。"""
    from . import cards as cards_lookup
    from .v3 import build_v3

    raw = module["raw"]
    document = {**raw}
    cards_out = {}
    for slot in raw.get("cast") or []:
        card_id = slot.get("card_id", "")
        card = cards_lookup.get_card(conn, card_id)
        if not card:
            continue
        payload = card["payload"]
        template = payload_to_garden_template(payload, card_id)
        entry = {"template": template}
        if payload.get("name") or payload.get("background") or payload.get("description"):
            ccv3 = build_v3(payload)["data"]
            # Garden 校验要求 extensions.soundsea 存在时 source.card_id 非空，
            # 没有真实源 ID（没走过 V3 导入）的卡就填库内 card_id 兜底，避免被拒收。
            soundsea_ext = (ccv3.get("extensions") or {}).get("soundsea")
            if soundsea_ext is not None and not (soundsea_ext.get("source") or {}).get("card_id"):
                soundsea_ext["source"] = {
                    **(soundsea_ext.get("source") or {}),
                    "card_id": card_id,
                    "revision": str(card.get("current_revision", 1)),
                }
            entry["ccv3"] = ccv3
        cards_out[card_id] = entry
    document["cards"] = cards_out
    return document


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
    out["is_sample"] = mod_id == SAMPLE_MODULE_ID
    out["assets"] = list_module_assets(conn, mod_id)
    return out


def list_modules(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT modules.*, module_revisions.payload_json AS current_payload "
        "FROM modules LEFT JOIN module_revisions "
        "ON module_revisions.module_id=modules.module_id "
        "AND module_revisions.revision=modules.current_revision "
        "ORDER BY CASE WHEN modules.module_id=? THEN 0 ELSE 1 END, modules.updated_at DESC",
        (SAMPLE_MODULE_ID,),
    ).fetchall()
    out = []
    for row in rows:
        module = dict(row)
        raw = json.loads(module.pop("current_payload") or "{}")
        manifest = ((raw.get("module") or {}).get("manifest") or {})
        module["title_en"] = manifest.get("title_en") or ""
        module["description"] = manifest.get("description") or ""
        module["cast_count"] = len(raw.get("cast") or [])
        module["is_sample"] = module["module_id"] == SAMPLE_MODULE_ID
        module["assets"] = list_module_assets(conn, module["module_id"])
        out.append(module)
    return out
