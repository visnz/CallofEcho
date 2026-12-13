CREATE TABLE IF NOT EXISTS prompts (
  prompt_id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  group_name TEXT NOT NULL DEFAULT '',
  pinned INTEGER NOT NULL DEFAULT 0,
  deleted_at TEXT,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS prompt_images (
  image_id TEXT PRIMARY KEY,
  prompt_id TEXT NOT NULL REFERENCES prompts(prompt_id) ON DELETE CASCADE,
  rel_path TEXT NOT NULL UNIQUE,
  filename TEXT NOT NULL DEFAULT '',
  mime TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompt_revisions (
  prompt_id TEXT NOT NULL REFERENCES prompts(prompt_id) ON DELETE CASCADE,
  revision TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  summary TEXT NOT NULL,
  group_name TEXT NOT NULL,
  PRIMARY KEY (prompt_id, revision)
);

CREATE TABLE IF NOT EXISTS prompt_revision_files (
  prompt_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  image_id TEXT NOT NULL,
  rel_path TEXT NOT NULL,
  mime TEXT NOT NULL,
  filename TEXT NOT NULL,
  PRIMARY KEY (prompt_id, revision, image_id),
  FOREIGN KEY (prompt_id, revision) REFERENCES prompt_revisions(prompt_id, revision) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_prompt_images ON prompt_images(prompt_id);
