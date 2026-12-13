CREATE TABLE IF NOT EXISTS poses (
  pose_id        TEXT PRIMARY KEY,
  title          TEXT NOT NULL,
  description    TEXT NOT NULL DEFAULT '',
  suggested_use  TEXT NOT NULL DEFAULT '',
  metadata_json  TEXT NOT NULL DEFAULT '{}',
  is_private     INTEGER NOT NULL DEFAULT 0 CHECK (is_private IN (0, 1)),
  is_sample      INTEGER NOT NULL DEFAULT 0 CHECK (is_sample IN (0, 1)),
  model_path     TEXT NOT NULL,
  thumbnail_path TEXT,
  reference_path TEXT,
  reference_mime TEXT,
  clip_count     INTEGER NOT NULL,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_poses_created ON poses(created_at DESC, pose_id DESC);
CREATE INDEX IF NOT EXISTS idx_poses_sample_created ON poses(is_sample DESC, created_at DESC, pose_id DESC);
CREATE TABLE IF NOT EXISTS pose_body (
  singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
  model_id  TEXT NOT NULL,
  filename  TEXT NOT NULL
);
