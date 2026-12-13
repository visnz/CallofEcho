-- 声海回廊基础数据模型
-- 设计稿: docs/design-v1.md §3

CREATE TABLE meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE cards (
  card_id          TEXT PRIMARY KEY,          -- 站内稳定 ID（ULID）
  name             TEXT NOT NULL,
  nickname         TEXT,
  source_type      TEXT NOT NULL CHECK (source_type IN ('manual','v3','seiyuu','module')),
  current_revision INTEGER NOT NULL DEFAULT 1,
  pinned           INTEGER NOT NULL DEFAULT 0, -- 置顶
  group_name       TEXT,                        -- 分组
  is_private       INTEGER NOT NULL DEFAULT 0 CHECK (is_private IN (0, 1)),
  family_deleted   INTEGER NOT NULL DEFAULT 0 CHECK (family_deleted IN (0, 1)),
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL,
  deleted_at       TEXT                          -- 回收站标记
);

CREATE TABLE card_revisions (
  card_id      TEXT NOT NULL REFERENCES cards(card_id),
  revision     INTEGER NOT NULL,
  payload_json TEXT NOT NULL,                 -- 完整可编辑表示（含词条引用清单）
  entry_ids    TEXT NOT NULL DEFAULT '[]',    -- 本 revision 时的词条 ID 快照
  created_at   TEXT NOT NULL,
  change_note  TEXT,
  PRIMARY KEY (card_id, revision)
);

-- 跟随角色卡的可扩展词条（design-v1 §3.5）
CREATE TABLE entry_types (
  type_name   TEXT PRIMARY KEY,
  schema_json TEXT NOT NULL DEFAULT '{}',
  created_at  TEXT NOT NULL
);

CREATE TABLE card_entries (
  entry_id      TEXT PRIMARY KEY,
  card_id       TEXT NOT NULL REFERENCES cards(card_id),
  entry_type    TEXT NOT NULL,
  title         TEXT NOT NULL DEFAULT '',
  keys_json     TEXT NOT NULL DEFAULT '[]',   -- lore 触发键
  content_text  TEXT,                          -- text/lore 词条正文
  asset_id      TEXT,                          -- image/file 引用
  rel_path      TEXT,                          -- image/file 相对路径
  mime          TEXT,
  bytes         INTEGER,
  sha256        TEXT,
  position      INTEGER NOT NULL DEFAULT 0,
  enabled       INTEGER NOT NULL DEFAULT 1,
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL
);

CREATE TABLE card_assets (
  asset_id   TEXT PRIMARY KEY,
  card_id    TEXT NOT NULL REFERENCES cards(card_id),
  kind       TEXT NOT NULL DEFAULT 'image',   -- 人设图/立绘/头像原件
  mime       TEXT NOT NULL,
  bytes      INTEGER NOT NULL,
  sha256     TEXT NOT NULL,
  rel_path   TEXT NOT NULL,
  created_at TEXT NOT NULL
);

-- 声优图谱角色快照：与站内编辑/备注/记忆分开保存
CREATE TABLE seiyuu_snapshots (
  snapshot_id         TEXT PRIMARY KEY,
  card_id             TEXT NOT NULL REFERENCES cards(card_id),
  source_character_id TEXT NOT NULL,
  protocol_version    TEXT NOT NULL DEFAULT 'v1',
  imported_at         TEXT NOT NULL,
  payload_json        TEXT NOT NULL,          -- 白名单字段全量
  avatar_asset_id     TEXT,
  source_status       TEXT NOT NULL DEFAULT 'ok',
  UNIQUE (source_character_id)                -- 同源角色再次导入命中既有快照
);

CREATE TABLE v3_originals (
  card_id     TEXT PRIMARY KEY REFERENCES cards(card_id),
  rel_path    TEXT NOT NULL,                  -- 原 JSON/PNG 原件
  sha256      TEXT NOT NULL,
  imported_at TEXT NOT NULL
);

CREATE TABLE private_notes (
  owner_type TEXT NOT NULL,
  owner_id   TEXT NOT NULL,
  body       TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (owner_type, owner_id)
);

CREATE TABLE attachments (
  attachment_id TEXT PRIMARY KEY,
  owner_type    TEXT NOT NULL,
  owner_id      TEXT NOT NULL,
  rel_path      TEXT NOT NULL,
  sha256        TEXT NOT NULL,
  bytes         INTEGER NOT NULL,
  created_at    TEXT NOT NULL
);

CREATE TABLE idempotency_keys (
  key          TEXT PRIMARY KEY,
  result_json  TEXT NOT NULL,
  created_at   TEXT NOT NULL
);

-- 后续批次：模组 / 存档 / 对话 / 记忆
CREATE TABLE modules (
  module_id        TEXT PRIMARY KEY,
  name             TEXT NOT NULL,
  current_revision INTEGER NOT NULL DEFAULT 1,
  is_private       INTEGER NOT NULL DEFAULT 0 CHECK (is_private IN (0, 1)),
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL
);

CREATE TABLE module_revisions (
  module_id    TEXT NOT NULL REFERENCES modules(module_id),
  revision     INTEGER NOT NULL,
  payload_json TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  PRIMARY KEY (module_id, revision)
);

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

CREATE TABLE library_assets (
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

CREATE TABLE library_asset_tags (
  asset_id TEXT NOT NULL REFERENCES library_assets(asset_id) ON DELETE CASCADE,
  tag      TEXT NOT NULL,
  PRIMARY KEY (asset_id, tag)
);
CREATE INDEX idx_library_assets_collection_created
  ON library_assets(collection, created_at DESC);
CREATE INDEX idx_library_asset_tags_tag ON library_asset_tags(tag);

CREATE TABLE saves (
  save_id         TEXT PRIMARY KEY,
  module_id       TEXT REFERENCES modules(module_id),
  module_revision INTEGER,
  created_at      TEXT NOT NULL
);

CREATE TABLE conversations (
  conversation_id TEXT PRIMARY KEY,
  save_id         TEXT REFERENCES saves(save_id),
  card_id         TEXT REFERENCES cards(card_id),
  title           TEXT NOT NULL DEFAULT '',
  created_at      TEXT NOT NULL
);

CREATE TABLE messages (
  message_id      TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
  role            TEXT NOT NULL,
  body            TEXT NOT NULL,
  created_at      TEXT NOT NULL
);

CREATE TABLE memories (
  memory_id       TEXT PRIMARY KEY,
  kind            TEXT NOT NULL CHECK (kind IN ('manual','generated')),
  source_event_id TEXT,
  conversation_id TEXT REFERENCES conversations(conversation_id),
  card_id         TEXT REFERENCES cards(card_id),
  payload_json    TEXT NOT NULL,
  created_at      TEXT NOT NULL
);

-- 内置词条类型（新增类型只插入注册行，不改表结构）
INSERT INTO entry_types (type_name, schema_json, created_at) VALUES
  ('text',  '{"required":["content_text"]}',          datetime('now')),
  ('image', '{"required":["asset_id","rel_path"]}',   datetime('now')),
  ('file',  '{"required":["asset_id","rel_path"]}',   datetime('now')),
  ('lore',  '{"required":["content_text","keys_json"]}', datetime('now'));
