CREATE TABLE IF NOT EXISTS appearance_details (
  asset_id    TEXT PRIMARY KEY REFERENCES library_assets(asset_id) ON DELETE CASCADE,
  category    TEXT NOT NULL DEFAULT '',
  media_type  TEXT NOT NULL DEFAULT '',
  metadata_json TEXT NOT NULL DEFAULT '{}',
  is_private  INTEGER NOT NULL DEFAULT 0 CHECK (is_private IN (0, 1)),
  rating      INTEGER NOT NULL DEFAULT 0 CHECK (rating BETWEEN 0 AND 5)
);
CREATE INDEX IF NOT EXISTS idx_appearance_details_category ON appearance_details(category);

CREATE TABLE IF NOT EXISTS appearance_source_images (
  source_id   TEXT PRIMARY KEY,
  asset_id    TEXT NOT NULL REFERENCES appearance_details(asset_id) ON DELETE CASCADE,
  mime        TEXT NOT NULL,
  rel_path    TEXT NOT NULL UNIQUE,
  position    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_appearance_source_asset ON appearance_source_images(asset_id, position);

CREATE TABLE IF NOT EXISTS card_appearance_refs (
  card_id     TEXT NOT NULL REFERENCES cards(card_id) ON DELETE CASCADE,
  asset_id    TEXT NOT NULL REFERENCES library_assets(asset_id) ON DELETE CASCADE,
  PRIMARY KEY (card_id, asset_id)
);
