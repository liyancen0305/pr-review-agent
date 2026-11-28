PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS deliveries (
  delivery_id TEXT PRIMARY KEY,
  installation_id INTEGER NOT NULL,
  repository_id INTEGER NOT NULL,
  pr INTEGER NOT NULL,
  payload_digest TEXT NOT NULL,
  snapshot_id TEXT NOT NULL,
  received_at TEXT NOT NULL,
  payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots (
  snapshot_id TEXT PRIMARY KEY,
  repository_id INTEGER NOT NULL,
  pr INTEGER NOT NULL,
  base TEXT NOT NULL,
  head TEXT NOT NULL,
  requirement_digest TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  coverage_gaps TEXT NOT NULL DEFAULT '["git_objects_pending"]',
  material TEXT
);
CREATE TABLE IF NOT EXISTS outbox (
  outbox_id TEXT PRIMARY KEY,
  delivery_id TEXT NOT NULL UNIQUE REFERENCES deliveries(delivery_id),
  status TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0
);
CREATE TRIGGER IF NOT EXISTS immutable_delivery_update BEFORE UPDATE ON deliveries
BEGIN SELECT RAISE(ABORT, 'immutable delivery'); END;
CREATE TRIGGER IF NOT EXISTS immutable_delivery_delete BEFORE DELETE ON deliveries
BEGIN SELECT RAISE(ABORT, 'immutable delivery'); END;
CREATE TRIGGER IF NOT EXISTS immutable_snapshot_update BEFORE UPDATE ON snapshots
BEGIN SELECT RAISE(ABORT, 'immutable snapshot'); END;
CREATE TRIGGER IF NOT EXISTS immutable_snapshot_delete BEFORE DELETE ON snapshots
BEGIN SELECT RAISE(ABORT, 'immutable snapshot'); END;
