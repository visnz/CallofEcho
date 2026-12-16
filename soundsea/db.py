"""SQLite 连接与初始化。WAL 模式，备份用 Online Backup API 纳入已提交 WAL。"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from . import DATA_VERSION

SCHEMA_PATH = Path(__file__).parent / "schema.sql"
CARD_VERSION_SCHEMA_PATH = SCHEMA_PATH.with_name("card_version_schema.sql")
PROMPT_SCHEMA_PATH = SCHEMA_PATH.with_name("prompt_schema.sql")
POSE_SCHEMA_PATH = SCHEMA_PATH.with_name("pose_schema.sql")
APPEARANCE_SCHEMA_PATH = SCHEMA_PATH.with_name("appearance_schema.sql")
FILAMENT_SCHEMA_PATH = SCHEMA_PATH.with_name("filament_schema.sql")
FILAMENT_TABLES = ("filaments", "filament_captures")


def install_replica_tracking(conn: sqlite3.Connection, tables) -> None:
    for table in tables:
        schema = conn.execute(f"PRAGMA table_info({table})").fetchall()
        if not any(row["pk"] for row in schema):
            raise ValueError(f"同步表缺少主键：{table}")
        fields = [row["name"] for row in schema]
        for action, before, after in (("INSERT", None, "NEW"), ("UPDATE", "OLD", "NEW"), ("DELETE", "OLD", None)):
            def image(alias):
                return ("json_object(" + ",".join(f"'{field}',{alias}.{field}" for field in fields) + ")"
                        if alias else "NULL")
            conn.execute(f"""CREATE TRIGGER IF NOT EXISTS sync_guard_{table}_{action} BEFORE {action} ON {table}
                WHEN EXISTS(SELECT 1 FROM sync_state WHERE replay=0 AND owner<>node)
                BEGIN SELECT RAISE(ABORT,'replica is read-only'); END""")
            conn.execute(f"""CREATE TRIGGER IF NOT EXISTS sync_record_{table}_{action} AFTER {action} ON {table}
                WHEN EXISTS(SELECT 1 FROM sync_state WHERE replay=0)
                BEGIN INSERT INTO sync_log(op,tab,prior,next,epoch)
                SELECT lower(hex(randomblob(16))),'{table}',{image(before)},{image(after)},epoch
                FROM sync_state; END""")


def ensure_filament_schema(conn: sqlite3.Connection, *, private: bool = False) -> None:
    with conn:
        conn.executescript("BEGIN IMMEDIATE;\n" + FILAMENT_SCHEMA_PATH.read_text(encoding="utf-8"))
        if private:
            install_replica_tracking(conn, FILAMENT_TABLES)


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
        conn.executescript(CARD_VERSION_SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.executescript(PROMPT_SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.executescript(POSE_SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.executescript(APPEARANCE_SCHEMA_PATH.read_text(encoding="utf-8"))
        ensure_filament_schema(conn)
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


def migrate(conn: sqlite3.Connection, *, private: bool = False) -> None:
    """把旧版本库迁到当前 DATA_VERSION。每步幂等，失败保留原库。"""
    current = data_version(conn)
    if private:
        if current != 10000 + DATA_VERSION:
            raise ValueError("私有双端数据库版本不匹配")
        return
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
        conn.execute("UPDATE meta SET value='2' WHERE key='data_version'")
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
        current = 2

    if current < 3:
        card_columns = {r[1] for r in conn.execute("PRAGMA table_info(cards)")}
        module_columns = {r[1] for r in conn.execute("PRAGMA table_info(modules)")}
        if "is_private" not in card_columns:
            conn.execute(
                "ALTER TABLE cards ADD COLUMN is_private INTEGER NOT NULL DEFAULT 0 "
                "CHECK (is_private IN (0, 1))"
            )
        if "is_private" not in module_columns:
            conn.execute(
                "ALTER TABLE modules ADD COLUMN is_private INTEGER NOT NULL DEFAULT 0 "
                "CHECK (is_private IN (0, 1))"
            )
        conn.executescript("""
CREATE TABLE IF NOT EXISTS library_assets (
  asset_id    TEXT PRIMARY KEY,
  collection  TEXT NOT NULL CHECK (collection IN ('appearance', 'poses')),
  title       TEXT NOT NULL,
  notes       TEXT NOT NULL DEFAULT '',
  mime        TEXT NOT NULL,
  bytes       INTEGER NOT NULL,
  sha256      TEXT NOT NULL,
  rel_path    TEXT NOT NULL UNIQUE,
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS library_asset_tags (
  asset_id TEXT NOT NULL REFERENCES library_assets(asset_id) ON DELETE CASCADE,
  tag      TEXT NOT NULL,
  PRIMARY KEY (asset_id, tag)
);
CREATE INDEX IF NOT EXISTS idx_library_assets_collection_created
  ON library_assets(collection, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_library_asset_tags_tag ON library_asset_tags(tag);
""")
        conn.execute("UPDATE meta SET value='3' WHERE key='data_version'")
        conn.commit()
        current = 3

    if current < 4:
        # 旧姿态图片继续留在图库，可在旧参考图页查阅。
        conn.executescript(
            "BEGIN IMMEDIATE;\n"
            + POSE_SCHEMA_PATH.read_text(encoding="utf-8")
            + "\nUPDATE meta SET value='4' WHERE key='data_version';\nCOMMIT;"
        )

    if current < 5:
        conn.executescript(
            "BEGIN IMMEDIATE;\n"
            + APPEARANCE_SCHEMA_PATH.read_text(encoding="utf-8")
            + "\nUPDATE meta SET value='5' WHERE key='data_version';\nCOMMIT;"
        )
        current = 5

    if current < 6:
        conn.executescript("""
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS module_assets (
  asset_id   TEXT PRIMARY KEY,
  module_id  TEXT NOT NULL REFERENCES modules(module_id) ON DELETE CASCADE,
  kind       TEXT NOT NULL CHECK (kind IN ('visual', 'cover')),
  mime       TEXT NOT NULL,
  bytes      INTEGER NOT NULL,
  sha256     TEXT NOT NULL,
  rel_path   TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  UNIQUE (module_id, kind)
);
UPDATE meta SET value='6' WHERE key='data_version';
COMMIT;
""")
        current = 6

    if current < 7:
        conn.execute("BEGIN IMMEDIATE")
        try:
            pose_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(poses)").fetchall()
            }
            if "is_sample" not in pose_columns:
                conn.execute(
                    "ALTER TABLE poses ADD COLUMN is_sample INTEGER NOT NULL DEFAULT 0 "
                    "CHECK (is_sample IN (0, 1))"
                )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_poses_sample_created "
                "ON poses(is_sample DESC, created_at DESC, pose_id DESC)"
            )
            conn.execute("UPDATE meta SET value='7' WHERE key='data_version'")
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    if current < 8:
        # SQLite 不能直接放宽 CHECK，原图及其路径保持不变。
        try:
            conn.executescript("""
BEGIN IMMEDIATE;
ALTER TABLE module_assets RENAME TO module_assets_v7;
CREATE TABLE module_assets (
  asset_id   TEXT PRIMARY KEY,
  module_id  TEXT NOT NULL REFERENCES modules(module_id) ON DELETE CASCADE,
  kind       TEXT NOT NULL CHECK (kind IN ('visual', 'cover') OR kind GLOB 'custom:?*'),
  mime       TEXT NOT NULL,
  bytes      INTEGER NOT NULL,
  sha256     TEXT NOT NULL,
  rel_path   TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  UNIQUE (module_id, kind)
);
INSERT INTO module_assets SELECT * FROM module_assets_v7;
DROP TABLE module_assets_v7;
""" + PROMPT_SCHEMA_PATH.read_text(encoding="utf-8") + """
UPDATE meta SET value='8' WHERE key='data_version';
COMMIT;
""")
        except Exception:
            conn.rollback()
            raise

    if current < 9:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in conn.execute("PRAGMA table_info(appearance_details)")}
            if "metadata_json" not in columns:
                conn.execute("ALTER TABLE appearance_details ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'")
            conn.execute("UPDATE meta SET value='9' WHERE key='data_version'")

    if current < 10:
        try:
            conn.executescript("""
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS card_versions (
  card_id        TEXT PRIMARY KEY REFERENCES cards(card_id) ON DELETE CASCADE,
  root_card_id   TEXT NOT NULL REFERENCES cards(card_id) ON DELETE CASCADE,
  version_name   TEXT NOT NULL,
  parent_card_id TEXT REFERENCES cards(card_id) ON DELETE SET NULL,
  position       INTEGER NOT NULL DEFAULT 0 CHECK (position >= 0),
  created_at     TEXT NOT NULL,
  UNIQUE (root_card_id, version_name)
);
CREATE INDEX IF NOT EXISTS idx_card_versions_root_position
  ON card_versions(root_card_id, position, created_at);
ALTER TABLE cards ADD COLUMN family_deleted INTEGER NOT NULL DEFAULT 0
  CHECK (family_deleted IN (0, 1));
INSERT OR IGNORE INTO card_versions
  (card_id, root_card_id, version_name, position, created_at)
  SELECT card_id, card_id, '总卡', 0, created_at FROM cards;
UPDATE cards SET family_deleted=1 WHERE deleted_at IS NOT NULL;
UPDATE meta SET value='10' WHERE key='data_version';
COMMIT;
""")
        except Exception:
            conn.rollback()
            raise

    if current < 11:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            pose_columns = {row[1] for row in conn.execute("PRAGMA table_info(poses)")}
            if "metadata_json" not in pose_columns:
                conn.execute("ALTER TABLE poses ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'")
            attachment_columns = {row[1] for row in conn.execute("PRAGMA table_info(prompt_images)")}
            if "filename" not in attachment_columns:
                conn.execute("ALTER TABLE prompt_images ADD COLUMN filename TEXT NOT NULL DEFAULT ''")
            conn.execute("UPDATE meta SET value='11' WHERE key='data_version'")

    if current < 12:
        try:
            conn.executescript("""
BEGIN IMMEDIATE;
DROP TRIGGER IF EXISTS sync_card_version_active;
ALTER TABLE card_versions RENAME TO card_versions_v11;
DROP INDEX idx_card_versions_root_position;
""" + CARD_VERSION_SCHEMA_PATH.read_text(encoding="utf-8") + """
INSERT INTO card_versions
  (card_id, root_card_id, version_name, parent_card_id, position, created_at, is_active)
  SELECT v.card_id, v.root_card_id, v.version_name, v.parent_card_id, v.position,
         v.created_at, c.deleted_at IS NULL
  FROM card_versions_v11 v JOIN cards c ON c.card_id = v.card_id;
DROP TABLE card_versions_v11;
UPDATE meta SET value='12' WHERE key='data_version';
COMMIT;
""")
        except Exception:
            conn.rollback()
            raise

    if current < 13:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in conn.execute("PRAGMA table_info(appearance_details)")}
            if "rating" not in columns:
                conn.execute(
                    "ALTER TABLE appearance_details ADD COLUMN rating INTEGER NOT NULL DEFAULT 0"
                    " CHECK (rating BETWEEN 0 AND 5)"
                )
            conn.execute("UPDATE meta SET value='13' WHERE key='data_version'")

    if current < 14:
        try:
            conn.executescript("BEGIN IMMEDIATE;\n" + PROMPT_SCHEMA_PATH.read_text(encoding="utf-8") + """
INSERT OR IGNORE INTO prompt_revisions
  SELECT prompt_id, updated_at, title, body, summary, group_name FROM prompts;
INSERT OR IGNORE INTO prompt_revision_files
  SELECT r.prompt_id, r.revision, f.image_id, f.rel_path, f.mime, f.filename
  FROM prompts p JOIN prompt_revisions r ON r.prompt_id=p.prompt_id AND r.revision=p.updated_at
  JOIN prompt_images f ON f.prompt_id=p.prompt_id;
UPDATE meta SET value='14' WHERE key='data_version';
COMMIT;
""")
        except Exception:
            conn.rollback()
            raise
