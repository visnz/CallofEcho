CREATE TABLE card_versions (
  card_id        TEXT PRIMARY KEY REFERENCES cards(card_id) ON DELETE CASCADE,
  root_card_id   TEXT NOT NULL REFERENCES cards(card_id) ON DELETE CASCADE,
  version_name   TEXT NOT NULL,
  parent_card_id TEXT REFERENCES cards(card_id) ON DELETE SET NULL,
  position       INTEGER NOT NULL DEFAULT 0 CHECK (position >= 0),
  created_at     TEXT NOT NULL,
  is_active      INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);
CREATE INDEX idx_card_versions_root_position
  ON card_versions(root_card_id, position, created_at);
CREATE UNIQUE INDEX idx_card_versions_active_name
  ON card_versions(root_card_id, version_name) WHERE is_active = 1;

-- SQLite 的部分索引不能查询其他表。卡片的回收状态变化时同步索引列。
CREATE TRIGGER sync_card_version_active
AFTER UPDATE OF deleted_at ON cards
WHEN (OLD.deleted_at IS NULL) != (NEW.deleted_at IS NULL)
BEGIN
  UPDATE card_versions SET is_active = (NEW.deleted_at IS NULL)
  WHERE card_id = NEW.card_id;
END;
