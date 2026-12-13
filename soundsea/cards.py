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

def get_card_version_info(conn: sqlite3.Connection, card_id: str) -> dict:
    row = conn.execute(
        "SELECT cv.card_id, cv.root_card_id, cv.version_name, cv.parent_card_id,"
        " cv.position, cv.created_at, parent.version_name AS parent_version_name"
        " FROM card_versions cv LEFT JOIN card_versions parent"
        " ON parent.card_id=cv.parent_card_id WHERE cv.card_id=?",
        (card_id,),
    ).fetchone()
    if row:
        return dict(row)
    return {
        "card_id": card_id,
        "root_card_id": card_id,
        "version_name": "总卡",
        "parent_card_id": None,
        "position": 0,
        "created_at": "",
        "parent_version_name": None,
    }


def list_card_versions(
    conn: sqlite3.Connection, card_id: str, *, include_deleted: bool = False,
) -> list[dict]:
    info = get_card_version_info(conn, card_id)
    sql = (
        "SELECT cv.card_id, cv.root_card_id, cv.version_name, cv.parent_card_id,"
        " cv.position, c.name, c.nickname, c.deleted_at"
        " FROM card_versions cv JOIN cards c ON c.card_id=cv.card_id"
        " WHERE cv.root_card_id=?"
    )
    if not include_deleted:
        sql += " AND c.deleted_at IS NULL"
    sql += " ORDER BY cv.position, cv.created_at, cv.card_id"
    return [dict(row) for row in conn.execute(sql, (info["root_card_id"],)).fetchall()]


def _touch_family_root(conn: sqlite3.Connection, card_id: str, updated_at: str | None = None) -> None:
    info = get_card_version_info(conn, card_id)
    if info["root_card_id"] != card_id:
        conn.execute(
            "UPDATE cards SET updated_at=? WHERE card_id=?",
            (updated_at or utcnow(), info["root_card_id"]),
        )


def create_card(
    conn: sqlite3.Connection,
    name: str,
    payload: dict,
    source_type: str = "manual",
    nickname: str = "",
    change_note: str = "创建",
    *, commit: bool = True, root_card_id: str | None = None,
    version_name: str | None = None, parent_card_id: str | None = None,
    position: int | None = None,
) -> str:
    card_id = new_id("card")
    now = utcnow()
    family_root_id = root_card_id or card_id
    label = "总卡" if root_card_id is None else (version_name or "").strip()
    if not label:
        raise ValueError("版本名称不能为空")
    if root_card_id is not None and (label == "总卡" or len(label) > 80):
        raise ValueError("派生版本名称需为 1 到 80 个字符，且不能使用“总卡”")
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
    if position is None:
        if root_card_id is None:
            position = 0
        else:
            row = conn.execute(
                "SELECT COALESCE(MAX(position), 0) + 1 AS next_position"
                " FROM card_versions WHERE root_card_id=?",
                (family_root_id,),
            ).fetchone()
            position = int(row["next_position"])
    conn.execute(
        "INSERT INTO card_versions"
        " (card_id, root_card_id, version_name, parent_card_id, position, created_at)"
        " VALUES (?,?,?,?,?,?)",
        (card_id, family_root_id, label, parent_card_id, position, now),
    )
    if commit:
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
    card.update(get_card_version_info(conn, card_id))
    return card


UNGROUPED = "__none__"  # 分组筛选的哨兵值：只列出没有分组的卡


def list_cards(conn: sqlite3.Connection, q: str = "", source_type: str = "",
               group: str = "", trash: bool = False,
               include_versions: bool = False) -> list[dict]:
    """列表：置顶优先，回收站隔离。为上百张卡的规模设计。"""
    if trash:
        sql = "c.deleted_at IS NOT NULL"
    else:
        sql = "c.deleted_at IS NULL"
    sql = (
        "SELECT c.*, c.rowid AS ingest_order, cv.root_card_id, cv.version_name,"
        " (SELECT COUNT(*) FROM card_versions family"
        "  JOIN cards family_card ON family_card.card_id=family.card_id"
        "  WHERE family.root_card_id=cv.root_card_id"
        "  AND family_card.deleted_at IS NULL) AS version_count"
        " FROM cards c JOIN card_versions cv ON cv.card_id=c.card_id"
        f" WHERE {sql}"
    )
    params: list = []
    if q:
        pattern = f"%{q}%"
        sql += (
            " AND (c.name LIKE ? OR c.nickname LIKE ? OR EXISTS ("
            " SELECT 1 FROM card_versions match_v"
            " JOIN cards match_c ON match_c.card_id=match_v.card_id"
            " WHERE match_v.root_card_id=cv.root_card_id"
            " AND (match_v.version_name LIKE ? OR match_c.name LIKE ?"
            " OR match_c.nickname LIKE ?)))"
        )
        params.extend([pattern, pattern, pattern, pattern, pattern])
    if source_type:
        sql += " AND c.source_type=?"
        params.append(source_type)
    if group == UNGROUPED:
        # 样例卡不属于任何分组，只在「全部」里出现
        sql += " AND TRIM(COALESCE(c.group_name, '')) = '' AND c.card_id != ?"
        params.append(SAMPLE_CARD_ID)
    elif group:
        sql += " AND TRIM(c.group_name) = ?"
        params.append(group.strip())
    if not include_versions and not trash:
        sql += " AND cv.card_id=cv.root_card_id"
    sql += " ORDER BY (c.card_id=?) DESC, c.pinned DESC, c.updated_at DESC"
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
    conn.execute(
        "INSERT OR IGNORE INTO card_versions"
        " (card_id, root_card_id, version_name, position, created_at)"
        " VALUES (?, ?, '总卡', 0, ?)",
        (SAMPLE_CARD_ID, SAMPLE_CARD_ID, now),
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
            "SELECT DISTINCT TRIM(c.group_name) AS g FROM cards c"
            " JOIN card_versions cv ON cv.card_id=c.card_id"
            " WHERE c.deleted_at IS NULL AND cv.card_id=cv.root_card_id"
            " AND TRIM(COALESCE(c.group_name, '')) != '' ORDER BY g"
        ).fetchall()
    ]


def group_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """各分组卡数（不含回收站与样例卡）。键 UNGROUPED 为未分组，'' 为全部。"""
    out: dict[str, int] = {"": 0, UNGROUPED: 0}
    for r in conn.execute(
        "SELECT TRIM(COALESCE(c.group_name, '')) AS g, COUNT(*) AS n FROM cards c"
        " JOIN card_versions cv ON cv.card_id=c.card_id"
        " WHERE c.deleted_at IS NULL AND c.card_id != ?"
        " AND cv.card_id=cv.root_card_id GROUP BY g", (SAMPLE_CARD_ID,)
    ).fetchall():
        out[r["g"] or UNGROUPED] = out.get(r["g"] or UNGROUPED, 0) + r["n"]
        out[""] += r["n"]
    return out


def set_pinned(conn: sqlite3.Connection, card_id: str, pinned: bool) -> None:
    root_id = get_card_version_info(conn, card_id)["root_card_id"]
    conn.execute(
        "UPDATE cards SET pinned=? WHERE card_id IN "
        "(SELECT card_id FROM card_versions WHERE root_card_id=?)",
        (int(pinned), root_id),
    )
    conn.commit()


def set_private(conn: sqlite3.Connection, card_id: str, private: bool) -> None:
    root_id = get_card_version_info(conn, card_id)["root_card_id"]
    conn.execute(
        "UPDATE cards SET is_private=?, updated_at=? WHERE card_id IN "
        "(SELECT card_id FROM card_versions WHERE root_card_id=?)",
        (int(private), utcnow(), root_id),
    )
    conn.commit()


def set_group(conn: sqlite3.Connection, card_id: str, group: str | None, *, commit: bool = True) -> None:
    group = (group or "").strip()
    root_id = get_card_version_info(conn, card_id)["root_card_id"]
    conn.execute(
        "UPDATE cards SET group_name=? WHERE card_id IN "
        "(SELECT card_id FROM card_versions WHERE root_card_id=?)",
        (group or None, root_id),
    )
    if commit:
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


def soft_delete(conn: sqlite3.Connection, card_id: str, *, commit: bool = True) -> None:
    info = get_card_version_info(conn, card_id)
    now = utcnow()
    if info["root_card_id"] == card_id:
        conn.execute(
            "UPDATE cards SET deleted_at=?, family_deleted=1 WHERE card_id IN "
            "(SELECT card_id FROM card_versions WHERE root_card_id=?)"
            " AND deleted_at IS NULL",
            (now, card_id),
        )
    else:
        conn.execute(
            "UPDATE cards SET deleted_at=?, family_deleted=0 WHERE card_id=? AND deleted_at IS NULL",
            (now, card_id),
        )
    if commit:
        conn.commit()


def bulk_update(conn: sqlite3.Connection, card_ids: list[str], action: str, group: str = "") -> int:
    card_ids = list(dict.fromkeys(card_ids))
    if not card_ids:
        raise ValueError("请先勾选人设卡")
    if action not in ("group", "ungroup", "trash"):
        raise ValueError("未知的批量操作")
    group = group.strip()
    if action == "group" and (not group or len(group) > 80 or group == UNGROUPED):
        raise ValueError("请选择或填写 1 到 80 字的有效分组名称")
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        for card_id in card_ids:
            valid = conn.execute(
                "SELECT 1 FROM cards c JOIN card_versions v ON v.card_id=c.card_id "
                "WHERE c.card_id=? AND c.card_id=v.root_card_id AND c.deleted_at IS NULL",
                (card_id,),
            ).fetchone()
            if not valid or card_id == SAMPLE_CARD_ID:
                raise ValueError("所选卡片已变化，或包含不可批量操作的卡片，请刷新后重选")
        for card_id in card_ids:
            if action == "trash":
                soft_delete(conn, card_id, commit=False)
            else:
                set_group(conn, card_id, group if action == "group" else None, commit=False)
    return len(card_ids)


def restore_card(conn: sqlite3.Connection, card_id: str) -> list[tuple[str, str]]:
    renamed = []
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        state = conn.execute(
            "SELECT deleted_at, family_deleted FROM cards WHERE card_id=?", (card_id,)
        ).fetchone()
        if state is None:
            raise KeyError(card_id)
        if state["deleted_at"] is None:
            return renamed

        root_id = get_card_version_info(conn, card_id)["root_card_id"]
        family = list_card_versions(conn, root_id, include_deleted=True)
        restore_family = card_id == root_id or state["family_deleted"]
        family_ids = set()
        if restore_family:
            family_ids = {
                row["card_id"] for row in conn.execute(
                    "SELECT v.card_id FROM card_versions v JOIN cards c ON c.card_id=v.card_id"
                    " WHERE v.root_card_id=? AND c.family_deleted=1",
                    (root_id,),
                )
            }
        taken_names = {version["version_name"] for version in family if not version["deleted_at"]}
        for version in family:
            version_id = version["card_id"]
            if version_id != card_id and version_id not in family_ids:
                continue
            old_name = new_name = version["version_name"]
            number = 1
            while new_name in taken_names:
                suffix = "（已恢复）" if number == 1 else f"（已恢复 {number}）"
                new_name = old_name[:80 - len(suffix)] + suffix
                number += 1
            if new_name != old_name:
                conn.execute("UPDATE card_versions SET version_name=? WHERE card_id=?",
                             (new_name, version_id))
                renamed.append((old_name, new_name))
            conn.execute(
                "UPDATE cards SET deleted_at=NULL, family_deleted=0 WHERE card_id=?",
                (version_id,),
            )
            taken_names.add(new_name)
    return renamed


def purge_card(conn: sqlite3.Connection, assets_dir: Path, card_id: str) -> tuple[int, int]:
    """彻底删除回收站中的分卡，或已回收的整个人物。"""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT deleted_at FROM cards WHERE card_id=?", (card_id,)).fetchone()
        if row is None:
            raise KeyError(card_id)
        if card_id == SAMPLE_CARD_ID or row["deleted_at"] is None:
            raise ValueError("只能彻底删除回收站中的人设卡")
        root_id = get_card_version_info(conn, card_id)["root_card_id"]
        ids = [card_id]
        if root_id == card_id:
            family = list_card_versions(conn, card_id, include_deleted=True)
            if any(not version["deleted_at"] for version in family):
                raise ValueError("此人物还有未回收的分卡，请先将它们移入回收站")
            ids.extend(version["card_id"] for version in family if version["card_id"] != card_id)

        placeholders = ",".join("?" for _ in ids)
        where = f"card_id IN ({placeholders})"
        file_tables = ("card_assets", "card_entries", "v3_originals")
        paths = {
            row["rel_path"]
            for table in file_tables
            for row in conn.execute(f"SELECT rel_path FROM {table} WHERE {where}", ids)
            if row["rel_path"]
        }
        for table in ("conversations", "memories"):
            conn.execute(f"UPDATE {table} SET card_id=NULL WHERE {where}", ids)
        for table in (*file_tables, "card_revisions", "seiyuu_snapshots", "cards"):
            conn.execute(f"DELETE FROM {table} WHERE {where}", ids)
        if root_id != card_id:
            conn.execute("UPDATE cards SET updated_at=? WHERE card_id=?", (utcnow(), root_id))

        path_references = " UNION ALL ".join(
            f"SELECT 1 FROM {table} WHERE rel_path=?" for table in file_tables
        )
        unreferenced_paths = [
            path for path in paths
            if conn.execute(path_references, (path,) * len(file_tables)).fetchone() is None
        ]

    assets_root = assets_dir.resolve()
    failures = 0
    for rel_path in unreferenced_paths:
        path = assets_root / rel_path
        try:
            if not path.resolve().is_relative_to(assets_root):
                failures += 1
                continue
            path.unlink(missing_ok=True)
        except OSError:
            failures += 1
    return len(ids), failures


def clone_card(
    conn: sqlite3.Connection,
    assets_dir: Path,
    card_id: str,
    *,
    version_name: str | None = None,
) -> str:
    """克隆一张卡，或从现有版本派生一个同人物版本。"""
    src = get_card_any(conn, card_id)
    if src is None:
        raise KeyError(f"卡片不存在: {card_id}")
    is_version = version_name is not None
    root_card_id = None
    if is_version:
        version_name = (version_name or "").strip()
        if not version_name or len(version_name) > 80:
            raise ValueError("版本名称需为 1 到 80 个字符")
        if version_name == "总卡":
            raise ValueError("“总卡”是保留名称")
        if src["deleted_at"]:
            raise ValueError("请先恢复源版本，再从它派生")
        if card_id == SAMPLE_CARD_ID:
            raise ValueError("范例卡不能派生版本")
        version_info = get_card_version_info(conn, card_id)
        root_card_id = version_info["root_card_id"]

    payload = json.loads(json.dumps(src["payload"], ensure_ascii=False))
    name = src["name"] if is_version else f"{src['name']}（副本）"
    created_paths: list[Path] = []
    conn.execute("BEGIN IMMEDIATE")
    try:
        if is_version:
            if not conn.execute(
                "SELECT 1 FROM cards WHERE card_id=? AND deleted_at IS NULL", (card_id,)
            ).fetchone():
                raise ValueError("请先恢复源版本，再从它派生")
            if conn.execute(
                "SELECT 1 FROM card_versions WHERE root_card_id=? AND version_name=? AND is_active=1",
                (root_card_id, version_name),
            ).fetchone():
                raise ValueError("这个版本名称已经使用")
        new_card_id = create_card(
            conn,
            name,
            payload,
            "manual",
            src["nickname"] or "",
            (f"派生自「{src['name']}」的版本「{version_name}」"
             if is_version else f"克隆自「{src['name']}」（{card_id}）"),
            commit=False,
            root_card_id=root_card_id,
            version_name=version_name,
            parent_card_id=card_id if is_version else None,
        )
        if is_version:
            conn.execute(
                "UPDATE cards SET group_name=?, is_private=? WHERE card_id=?",
                (src["group_name"], src["is_private"], new_card_id),
            )

        asset_map: dict[str, dict] = {}

        def copy_asset(source_asset: dict) -> dict:
            source_path = assets_dir / source_asset["rel_path"]
            if not source_path.is_file():
                raise ValueError(f"源卡附件缺失，无法派生版本：{source_asset['rel_path']}")
            data = source_path.read_bytes()
            asset_id = new_id("asset")
            rel_path = f"{new_card_id}/{asset_id}"
            destination = assets_dir / rel_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            created_paths.append(destination)
            destination.write_bytes(data)
            copied = {
                "asset_id": asset_id,
                "card_id": new_card_id,
                "kind": source_asset["kind"],
                "mime": source_asset["mime"],
                "bytes": len(data),
                "sha256": sha256_bytes(data),
                "rel_path": rel_path,
                "created_at": utcnow(),
            }
            conn.execute(
                "INSERT INTO card_assets"
                " (asset_id, card_id, kind, mime, bytes, sha256, rel_path, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                tuple(copied[key] for key in (
                    "asset_id", "card_id", "kind", "mime", "bytes", "sha256",
                    "rel_path", "created_at",
                )),
            )
            return copied

        entries = list_entries(conn, card_id)
        linked_asset_ids = {entry["asset_id"] for entry in entries if entry["asset_id"]}
        for entry in entries:
            copied_asset = None
            source_asset_id = entry["asset_id"]
            if source_asset_id:
                if source_asset_id not in asset_map:
                    source_asset = get_asset(conn, source_asset_id)
                    if source_asset is None:
                        raise ValueError(f"源卡词条附件记录缺失：{entry['title'] or entry['entry_id']}")
                    asset_map[source_asset_id] = copy_asset(source_asset)
                copied_asset = asset_map[source_asset_id]
            elif entry["entry_type"] in ("image", "file"):
                raise ValueError(f"源卡词条缺少附件：{entry['title'] or entry['entry_id']}")

            now = utcnow()
            conn.execute(
                "INSERT INTO card_entries"
                " (entry_id, card_id, entry_type, title, keys_json, content_text,"
                " asset_id, rel_path, mime, bytes, sha256, position, enabled, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    new_id("entry"), new_card_id, entry["entry_type"], entry["title"],
                    entry["keys_json"], entry["content_text"],
                    (copied_asset or {}).get("asset_id"),
                    (copied_asset or {}).get("rel_path"),
                    (copied_asset or {}).get("mime"),
                    (copied_asset or {}).get("bytes"),
                    (copied_asset or {}).get("sha256"), entry["position"],
                    entry["enabled"], now, now,
                ),
            )

        if is_version:
            gallery_assets = conn.execute(
                "SELECT * FROM card_assets WHERE card_id=? ORDER BY created_at, asset_id",
                (card_id,),
            ).fetchall()
            for row in gallery_assets:
                if row["asset_id"] not in linked_asset_ids:
                    copy_asset(dict(row))
            conn.execute(
                "INSERT OR IGNORE INTO card_appearance_refs(card_id, asset_id)"
                " SELECT ?, asset_id FROM card_appearance_refs WHERE card_id=?",
                (new_card_id, card_id),
            )
            conn.execute(
                "UPDATE cards SET updated_at=? WHERE card_id=?",
                (utcnow(), root_card_id),
            )
        copied_entry_ids = [
            row["entry_id"] for row in conn.execute(
                "SELECT entry_id FROM card_entries WHERE card_id=? ORDER BY position",
                (new_card_id,),
            ).fetchall()
        ]
        conn.execute(
            "UPDATE card_revisions SET entry_ids=? WHERE card_id=? AND revision=1",
            (json.dumps(copied_entry_ids, ensure_ascii=False), new_card_id),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        for path in reversed(created_paths):
            if path.exists():
                path.unlink()
        directories = {path.parent for path in created_paths}
        for directory in directories:
            if directory.exists() and not any(directory.iterdir()):
                directory.rmdir()
        raise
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
    card.update(get_card_version_info(conn, card_id))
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
    version_info = get_card_version_info(conn, card_id)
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
    if version_info["root_card_id"] != card_id:
        conn.execute(
            "UPDATE cards SET updated_at=? WHERE card_id=?",
            (now, version_info["root_card_id"]),
        )
    conn.commit()
    return next_rev


def rename_card_version(conn: sqlite3.Connection, card_id: str, version_name: str) -> None:
    version_name = (version_name or "").strip()
    if not version_name or len(version_name) > 80:
        raise ValueError("版本名称需为 1 到 80 个字符")
    card = get_card_any(conn, card_id)
    if card is None:
        raise KeyError(f"卡片不存在: {card_id}")
    info = get_card_version_info(conn, card_id)
    active = conn.execute(
        "SELECT 1 FROM cards WHERE card_id=? AND deleted_at IS NULL", (card_id,)
    ).fetchone()
    if not active:
        raise ValueError("回收站中的版本不能重命名")
    if info["root_card_id"] == card_id:
        raise ValueError("总卡名称固定")
    if version_name == "总卡":
        raise ValueError("“总卡”是保留名称")
    duplicate = conn.execute(
        "SELECT 1 FROM card_versions"
        " WHERE root_card_id=? AND version_name=? AND is_active=1 AND card_id!=?",
        (info["root_card_id"], version_name, card_id),
    ).fetchone()
    if duplicate:
        raise ValueError("这个版本名称已经使用")
    now = utcnow()
    conn.execute(
        "UPDATE card_versions SET version_name=? WHERE card_id=?",
        (version_name, card_id),
    )
    conn.execute(
        "UPDATE cards SET updated_at=? WHERE card_id=?",
        (now, info["root_card_id"]),
    )
    conn.commit()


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
    *, commit: bool = True,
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
    _touch_family_root(conn, card_id)
    if commit:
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
    card_id = row["card_id"]
    conn.execute("DELETE FROM card_entries WHERE asset_id=?", (asset_id,))
    conn.execute("DELETE FROM card_assets WHERE asset_id=?", (asset_id,))
    _touch_family_root(conn, card_id)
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
    _touch_family_root(conn, card_id, now)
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
    row = conn.execute(
        "SELECT card_id FROM card_entries WHERE entry_id=?", (entry_id,)
    ).fetchone()
    conn.execute("DELETE FROM card_entries WHERE entry_id=?", (entry_id,))
    if row:
        _touch_family_root(conn, row["card_id"])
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
    *, commit: bool = True,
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
    if commit:
        conn.commit()
    return snapshot_id


def get_snapshot_for_card(conn: sqlite3.Connection, card_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM seiyuu_snapshots WHERE card_id=?", (card_id,)
    ).fetchone()
    return dict(row) if row else None
