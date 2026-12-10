"""SQLite 连接与初始化。WAL 模式，备份用 Online Backup API 纳入已提交 WAL。"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from . import DATA_VERSION

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: Path) -> None:
    if db_path.exists():
        raise SystemExit(f"数据库已存在: {db_path}（不覆盖既有库）")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.execute(
            "INSERT INTO meta(key, value) VALUES (?, ?)",
            ("data_version", str(DATA_VERSION)),
        )
        conn.commit()
    finally:
        conn.close()


def data_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM meta WHERE key='data_version'").fetchone()
    if row is None:
        raise SystemExit("数据库缺少 data_version，无法识别格式版本")
    return int(row["value"])


def migrate(conn: sqlite3.Connection) -> None:
    """把旧版本库迁到当前 DATA_VERSION。每步幂等，失败保留原库。"""
    current = data_version(conn)
    if current > DATA_VERSION:
        raise SystemExit(f"数据库版本 {current} 高于应用支持的 {DATA_VERSION}，请升级应用")
    if current < 2:
        # v1 → v2：cards 增加 pinned / group_name，source_type 放开 'module'
        # SQLite 不能修改 CHECK 约束，重建 cards 表（原型阶段数据量小）
        # 清理上次迁移可能留下的残表，保证幂等
        conn.execute("DROP TABLE IF EXISTS cards_v2")
        # DROP TABLE 在开启外键时会触发隐式 DELETE 的 FK 检查，迁移期间临时关闭
        isolation = conn.isolation_level
        conn.isolation_level = None
        conn.execute("PRAGMA foreign_keys=OFF")
        try:
            conn.executescript("""
CREATE TABLE cards_v2 (
  card_id          TEXT PRIMARY KEY,
  name             TEXT NOT NULL,
  nickname         TEXT,
  source_type      TEXT NOT NULL CHECK (source_type IN ('manual','v3','seiyuu','module')),
  current_revision INTEGER NOT NULL DEFAULT 1,
  pinned           INTEGER NOT NULL DEFAULT 0,
  group_name       TEXT,
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL,
  deleted_at       TEXT
);
INSERT INTO cards_v2 (card_id, name, nickname, source_type, current_revision, created_at, updated_at, deleted_at)
  SELECT card_id, name, nickname, source_type, current_revision, created_at, updated_at, deleted_at FROM cards;
DROP TABLE cards;
ALTER TABLE cards_v2 RENAME TO cards;
""")
        finally:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.isolation_level = isolation
        conn.execute(
            "UPDATE meta SET value=? WHERE key='data_version'", (str(DATA_VERSION),)
        )
        # 存量 payload 提升到通用模型（garden 扩展内嵌字段 → 顶层）
        from .v3 import lift_payload
        import json as _json
        for r in conn.execute("SELECT card_id, revision, payload_json FROM card_revisions").fetchall():
            lifted = lift_payload(_json.loads(r["payload_json"]))
            conn.execute(
                "UPDATE card_revisions SET payload_json=? WHERE card_id=? AND revision=?",
                (_json.dumps(lifted, ensure_ascii=False), r["card_id"], r["revision"]),
            )
        conn.commit()
