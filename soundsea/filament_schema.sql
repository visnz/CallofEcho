CREATE TABLE IF NOT EXISTS filaments (
  filament_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  brand TEXT NOT NULL,
  material TEXT NOT NULL,
  finish TEXT NOT NULL,
  color_code TEXT NOT NULL,
  batch TEXT NOT NULL,
  platform TEXT NOT NULL,
  purchase_url TEXT NOT NULL,
  notes TEXT NOT NULL,
  archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS filament_captures (
  capture_id TEXT PRIMARY KEY,
  filament_id TEXT NOT NULL REFERENCES filaments(filament_id),
  kind TEXT NOT NULL CHECK (kind IN ('reference','lookdev','desk')),
  lighting TEXT NOT NULL,
  camera TEXT NOT NULL,
  chart TEXT NOT NULL,
  print_settings TEXT NOT NULL,
  notes TEXT NOT NULL,
  color_hex TEXT NOT NULL,
  color_basis TEXT NOT NULL CHECK (color_basis IN ('','estimate','calibrated')),
  image_path TEXT UNIQUE,
  image_mime TEXT,
  raw_path TEXT UNIQUE,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS filament_captures_by_filament
  ON filament_captures(filament_id, kind, created_at DESC);
