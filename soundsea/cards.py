"""卡片 CRUD、revision 体系与可扩展词条（design-v1 §3.1/§3.5）。"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from pathlib import Path


def new_id(prefix: str) -> str:
    """站内稳定 ID：时间戳前缀 + uuid，可排序、可读。"""
    return f"{prefix}-{int(time.time() * 1000):013x}-{uuid.uuid4().hex[:8]}"


def utcnow() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- 卡片

def create_card(
    conn: sqlite3.Connection,
    name: str,
    payload: dict,
    source_type: str = "manual",
    nickname: str = "",
    change_note: str = "创建",
) -> str:
    card_id = new_id("card")
    now = utcnow()
    conn.execute(
        "INSERT INTO cards(card_id, name, nickname, source_type, current_revision, created_at, updated_at)"
        " VALUES (?,?,?,?,1,?,?)",
        (card_id, name, nickname, source_type, now, now),
    )
    conn.execute(
        "INSERT INTO card_revisions(card_id, revision, payload_json, created_at, change_note)"
        " VALUES (?,?,?,?,?)",
        (card_id, 1, json.dumps(payload, ensure_ascii=False), now, change_note),
    )
    conn.commit()
    return card_id


def get_card(conn: sqlite3.Connection, card_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM cards WHERE card_id=? AND deleted_at IS NULL", (card_id,)
    ).fetchone()
    if row is None:
        return None
    rev = conn.execute(
        "SELECT payload_json FROM card_revisions WHERE card_id=? AND revision=?",
        (card_id, row["current_revision"]),
    ).fetchone()
    card = dict(row)
    card["payload"] = json.loads(rev["payload_json"]) if rev else {}
    return card


UNGROUPED = "__none__"  # 分组筛选的哨兵值：只列出没有分组的卡


def list_cards(conn: sqlite3.Connection, q: str = "", source_type: str = "",
               group: str = "", trash: bool = False) -> list[dict]:
    """列表：置顶优先，回收站隔离。为上百张卡的规模设计。"""
    if trash:
        sql = "SELECT * FROM cards WHERE deleted_at IS NOT NULL"
    else:
        sql = "SELECT * FROM cards WHERE deleted_at IS NULL"
    params: list = []
    if q:
        sql += " AND (name LIKE ? OR nickname LIKE ?)"
        params += [f"%{q}%", f"%{q}%"]
    if source_type:
        sql += " AND source_type=?"
        params.append(source_type)
    if group == UNGROUPED:
        # 样例卡不属于任何分组，只在「全部」里出现
        sql += " AND TRIM(COALESCE(group_name, '')) = '' AND card_id != ?"
        params.append(SAMPLE_CARD_ID)
    elif group:
        sql += " AND TRIM(group_name) = ?"
        params.append(group.strip())
    sql += " ORDER BY (card_id=?) DESC, pinned DESC, updated_at DESC"
    params.append(SAMPLE_CARD_ID)
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def list_avatars(conn: sqlite3.Connection, card_ids: list[str]) -> dict[str, str]:
    """批量取每张卡的视觉图（avatar 槽最新一张），供列表页当头像用。"""
    if not card_ids:
        return {}
    marks = ",".join("?" for _ in card_ids)
    rows = conn.execute(
        f"SELECT card_id, asset_id, MAX(created_at) FROM card_assets"
        f" WHERE kind='avatar' AND card_id IN ({marks}) GROUP BY card_id",
        card_ids,
    ).fetchall()
    return {r["card_id"]: r["asset_id"] for r in rows}


# ---------------------------------------------------------------- 样例卡

SAMPLE_CARD_ID = "card-sample"


def ensure_sample_card(conn: sqlite3.Connection, make_payload) -> bool:
    """样例卡不存在就建一张（永远置顶、不可编辑/删除）。返回是否新建。"""
    if conn.execute("SELECT 1 FROM cards WHERE card_id=?", (SAMPLE_CARD_ID,)).fetchone():
        return False
    payload = make_payload()
    now = utcnow()
    conn.execute(
        "INSERT INTO cards(card_id, name, nickname, source_type, pinned, current_revision,"
        " created_at, updated_at) VALUES (?,?,?,?,1,1,?,?)",
        (SAMPLE_CARD_ID, "范例卡", "复制后可修改", "manual", now, now),
    )
    conn.execute(
        "INSERT INTO card_revisions(card_id, revision, payload_json, created_at, change_note)"
        " VALUES (?,?,?,?,?)",
        (SAMPLE_CARD_ID, 1, json.dumps(payload, ensure_ascii=False), now, "创建样例卡"),
    )
    conn.commit()
    return True


def refresh_sample_card(conn: sqlite3.Connection, payload: dict) -> int:
    """按当前通用模型重新生成样例内容，写成新 revision；顺带保证它未被删除、仍置顶。"""
    conn.execute("UPDATE cards SET deleted_at=NULL, pinned=1 WHERE card_id=?", (SAMPLE_CARD_ID,))
    return update_card(conn, SAMPLE_CARD_ID, payload, "范例卡", "复制后可修改", "更新字段")


def list_groups(conn: sqlite3.Connection) -> list[str]:
    return [
        r["g"]
        for r in conn.execute(
            "SELECT DISTINCT TRIM(group_name) AS g FROM cards WHERE deleted_at IS NULL"
            " AND TRIM(COALESCE(group_name, '')) != '' ORDER BY g"
        ).fetchall()
    ]


def group_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """各分组卡数（不含回收站与样例卡）。键 UNGROUPED 为未分组，'' 为全部。"""
    out: dict[str, int] = {"": 0, UNGROUPED: 0}
    for r in conn.execute(
        "SELECT TRIM(COALESCE(group_name, '')) AS g, COUNT(*) AS n FROM cards"
        " WHERE deleted_at IS NULL AND card_id != ? GROUP BY g", (SAMPLE_CARD_ID,)
    ).fetchall():
        out[r["g"] or UNGROUPED] = out.get(r["g"] or UNGROUPED, 0) + r["n"]
        out[""] += r["n"]
    return out


def set_pinned(conn: sqlite3.Connection, card_id: str, pinned: bool) -> None:
    conn.execute("UPDATE cards SET pinned=? WHERE card_id=?", (int(pinned), card_id))
    conn.commit()


def set_private(conn: sqlite3.Connection, card_id: str, private: bool) -> None:
    conn.execute(
        "UPDATE cards SET is_private=?, updated_at=? WHERE card_id=?",
        (int(private), utcnow(), card_id),
    )
    conn.commit()


def set_group(conn: sqlite3.Connection, card_id: str, group: str | None) -> None:
    group = (group or "").strip()
    conn.execute("UPDATE cards SET group_name=? WHERE card_id=?", (group or None, card_id))
    conn.commit()


def rename_group(conn: sqlite3.Connection, old_name: str, new_name: str) -> int:
    old_name, new_name = old_name.strip(), new_name.strip()
    if not old_name or old_name == UNGROUPED:
        raise ValueError("只能重命名已有分组")
    if not new_name or len(new_name) > 80:
        raise ValueError("分组名称需为 1 到 80 个字符")
    if old_name == new_name:
        return 0
    exists = conn.execute(
        "SELECT 1 FROM cards WHERE deleted_at IS NULL AND TRIM(group_name)=? LIMIT 1",
        (new_name,),
    ).fetchone()
    if exists:
        raise ValueError("已有同名分组，重命名不会合并分组")
    conn.execute(
        "UPDATE cards SET group_name=? WHERE TRIM(group_name)=?",
        (new_name, old_name),
    )
    count = conn.execute("SELECT changes()").fetchone()[0]
    conn.commit()
    return count


def soft_delete(conn: sqlite3.Connection, card_id: str) -> None:
    conn.execute("UPDATE cards SET deleted_at=? WHERE card_id=?", (utcnow(), card_id))
    conn.commit()


def restore_card(conn: sqlite3.Connection, card_id: str) -> None:
    conn.execute("UPDATE cards SET deleted_at=NULL WHERE card_id=?", (card_id,))
    conn.commit()


def clone_card(conn: sqlite3.Connection, assets_dir: Path, card_id: str) -> str:
    """克隆一张卡：payload 深拷贝，词条与图片/附件复制到新卡名下，独立管理。"""
    src = get_card_any(conn, card_id)
    if src is None:
        raise KeyError(f"卡片不存在: {card_id}")
    payload = json.loads(json.dumps(src["payload"], ensure_ascii=False))
    name = f"{src['name']}（副本）"
    new_card_id = create_card(
        conn, name, payload, "manual", src["nickname"] or "",
        f"克隆自「{src['name']}」（{card_id}）",
    )
    for e in list_entries(conn, card_id):
        asset = None
        if e["rel_path"]:
            src_path = assets_dir / e["rel_path"]
            if src_path.exists():
                kind = "image" if e["entry_type"] == "image" else "file"
                asset_id = save_asset(conn, assets_dir, new_card_id,
                                      src_path.read_bytes(), e["mime"] or "application/octet-stream",
                                      kind=kind)
                asset = get_asset(conn, asset_id)
        add_entry(conn, new_card_id, e["entry_type"], e["title"] or "",
                  json.loads(e["keys_json"]) if e["keys_json"] else [],
                  e["content_text"], asset)
    return new_card_id


def get_card_any(conn: sqlite3.Connection, card_id: str) -> dict | None:
    """含回收站中的卡（详情页和恢复用）。"""
    row = conn.execute("SELECT * FROM cards WHERE card_id=?", (card_id,)).fetchone()
    if row is None:
        return None
    rev = conn.execute(
        "SELECT payload_json FROM card_revisions WHERE card_id=? AND revision=?",
        (card_id, row["current_revision"]),
    ).fetchone()
    card = dict(row)
    card["payload"] = json.loads(rev["payload_json"]) if rev else {}
    return card


def update_card(
    conn: sqlite3.Connection,
    card_id: str,
    payload: dict,
    name: str,
    nickname: str = "",
    change_note: str = "",
) -> int:
    """编辑产生新 revision；旧版本只读。"""
    row = conn.execute(
        "SELECT current_revision FROM cards WHERE card_id=? AND deleted_at IS NULL",
        (card_id,),
    ).fetchone()
    if row is None:
        raise KeyError(f"卡片不存在: {card_id}")
    next_rev = row["current_revision"] + 1
    now = utcnow()
    entry_ids = json.dumps(
        [e["entry_id"] for e in list_entries(conn, card_id)], ensure_ascii=False
    )
    conn.execute(
        "INSERT INTO card_revisions(card_id, revision, payload_json, entry_ids, created_at, change_note)"
        " VALUES (?,?,?,?,?,?)",
        (card_id, next_rev, json.dumps(payload, ensure_ascii=False), entry_ids, now, change_note),
    )
    conn.execute(
        "UPDATE cards SET name=?, nickname=?, current_revision=?, updated_at=? WHERE card_id=?",
        (name, nickname, next_rev, now, card_id),
    )
    conn.commit()
    return next_rev


def list_revisions(conn: sqlite3.Connection, card_id: str) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT revision, created_at, change_note FROM card_revisions WHERE card_id=? ORDER BY revision DESC",
            (card_id,),
        ).fetchall()
    ]


# ---------------------------------------------------------------- 资源与附件

def save_asset(
    conn: sqlite3.Connection,
    assets_dir: Path,
    card_id: str,
    data: bytes,
    mime: str,
    kind: str = "image",
    max_bytes: int = 8 * 1024 * 1024,
) -> str:
    """保存图片/文件原件，返回 asset_id。资源独立 ID，相对路径引用。"""
    if len(data) > max_bytes:
        raise ValueError(f"文件超过 {max_bytes // (1024 * 1024)} MiB 上限")
    digest = sha256_bytes(data)
    asset_id = new_id("asset")
    rel_path = f"{card_id}/{asset_id}"
    dest = assets_dir / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    conn.execute(
        "INSERT INTO card_assets(asset_id, card_id, kind, mime, bytes, sha256, rel_path, created_at)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (asset_id, card_id, kind, mime, len(data), digest, rel_path, utcnow()),
    )
    conn.commit()
    return asset_id


def get_asset(conn: sqlite3.Connection, asset_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM card_assets WHERE asset_id=?", (asset_id,)
    ).fetchone()
    return dict(row) if row else None


def delete_asset(conn: sqlite3.Connection, assets_dir: Path, asset_id: str) -> None:
    """删除资源：DB 记录 + 磁盘文件；顺带清理引用它的词条，避免悬空引用。"""
    row = get_asset(conn, asset_id)
    if row is None:
        return
    conn.execute("DELETE FROM card_entries WHERE asset_id=?", (asset_id,))
    conn.execute("DELETE FROM card_assets WHERE asset_id=?", (asset_id,))
    conn.commit()
    path = assets_dir / row["rel_path"]
    if path.exists():
        path.unlink()


def list_gallery(conn: sqlite3.Connection, card_id: str) -> dict:
    """视觉栏四槽位 + 自定义区。avatar/portrait/illustration 取最新一张，
    expression 按时间正序全部返回，custom 为自定义图片。
    被词条引用的资源归词条区展示，不进自定义区，避免重复。"""
    linked = {
        r["asset_id"]
        for r in conn.execute(
            "SELECT asset_id FROM card_entries WHERE card_id=? AND asset_id IS NOT NULL",
            (card_id,),
        ).fetchall()
    }
    gallery = {"avatar": None, "portrait": None, "illustration": None,
               "expressions": [], "customs": []}
    rows = conn.execute(
        "SELECT asset_id, kind, mime, created_at FROM card_assets WHERE card_id=?"
        " ORDER BY created_at", (card_id,),
    ).fetchall()
    for a in rows:
        kind = a["kind"]
        if kind in ("avatar", "portrait", "illustration"):
            gallery[kind] = dict(a)  # 后到的覆盖，取最新
        elif kind == "expression":
            gallery["expressions"].append(dict(a))
        elif kind == "custom" or (kind == "image" and a["asset_id"] not in linked):
            gallery["customs"].append(dict(a))
    return gallery


# ---------------------------------------------------------------- 词条

def list_entry_types(conn: sqlite3.Connection) -> list[str]:
    return [r["type_name"] for r in conn.execute("SELECT type_name FROM entry_types").fetchall()]


def add_entry(
    conn: sqlite3.Connection,
    card_id: str,
    entry_type: str,
    title: str = "",
    keys: list[str] | None = None,
    content_text: str | None = None,
    asset: dict | None = None,
) -> str:
    if entry_type not in list_entry_types(conn):
        raise ValueError(f"未注册的词条类型: {entry_type}")
    if entry_type in ("image", "file") and not asset:
        raise ValueError(f"{entry_type} 词条需要附件")
    if entry_type in ("text", "lore") and not content_text:
        raise ValueError(f"{entry_type} 词条需要正文")
    entry_id = new_id("entry")
    now = utcnow()
    conn.execute(
        "INSERT INTO card_entries(entry_id, card_id, entry_type, title, keys_json, content_text,"
        " asset_id, rel_path, mime, bytes, sha256, position, enabled, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)",
        (
            entry_id,
            card_id,
            entry_type,
            title,
            json.dumps(keys or [], ensure_ascii=False),
            content_text,
            (asset or {}).get("asset_id"),
            (asset or {}).get("rel_path"),
            (asset or {}).get("mime"),
            (asset or {}).get("bytes"),
            (asset or {}).get("sha256"),
            int(time.time() * 1000),
            now,
            now,
        ),
    )
    conn.commit()
    return entry_id


def list_entries(conn: sqlite3.Connection, card_id: str) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM card_entries WHERE card_id=? ORDER BY position",
            (card_id,),
        ).fetchall()
    ]


def delete_entry(conn: sqlite3.Connection, entry_id: str) -> None:
    conn.execute("DELETE FROM card_entries WHERE entry_id=?", (entry_id,))
    conn.commit()


# ---------------------------------------------------------------- 声优图谱快照

def snapshot_by_source(conn: sqlite3.Connection, source_character_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM seiyuu_snapshots WHERE source_character_id=?",
        (source_character_id,),
    ).fetchone()
    return dict(row) if row else None


def save_snapshot(
    conn: sqlite3.Connection,
    card_id: str,
    source_character_id: str,
    payload: dict,
    protocol_version: str = "v1",
    avatar_asset_id: str | None = None,
    source_status: str = "ok",
) -> str:
    snapshot_id = new_id("snap")
    conn.execute(
        "INSERT INTO seiyuu_snapshots(snapshot_id, card_id, source_character_id, protocol_version,"
        " imported_at, payload_json, avatar_asset_id, source_status)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (
            snapshot_id,
            card_id,
            source_character_id,
            protocol_version,
            utcnow(),
            json.dumps(payload, ensure_ascii=False),
            avatar_asset_id,
            source_status,
        ),
    )
    conn.commit()
    return snapshot_id


def get_snapshot_for_card(conn: sqlite3.Connection, card_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM seiyuu_snapshots WHERE card_id=?", (card_id,)
    ).fetchone()
    return dict(row) if row else None
