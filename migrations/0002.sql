CREATE TABLE IF NOT EXISTS control (
  singleton INTEGER PRIMARY KEY CHECK(singleton=1),
  stopped INTEGER NOT NULL DEFAULT 0,
  stop_epoch INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO control(singleton) VALUES(1);
CREATE TABLE IF NOT EXISTS versions (
  version_id TEXT PRIMARY KEY,
  delivery_id TEXT NOT NULL UNIQUE,
  pr_key TEXT NOT NULL,
  version_no INTEGER NOT NULL,
  snapshot_id TEXT NOT NULL,
  predecessor TEXT,
  state TEXT NOT NULL DEFAULT 'QUEUED',
  run_id TEXT UNIQUE,
  lease_epoch INTEGER NOT NULL DEFAULT 0,
  stop_epoch INTEGER,
  owner TEXT,
  lease_until REAL,
  started_at REAL,
  UNIQUE(pr_key, version_no)
);
CREATE TABLE IF NOT EXISTS events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT,
  version_id TEXT,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL,
  prev_hash TEXT NOT NULL,
  event_hash TEXT NOT NULL UNIQUE,
  time REAL NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'append-only audit'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'append-only audit'); END;
CREATE TABLE IF NOT EXISTS requests (
  request_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  version_id TEXT NOT NULL,
  lease_epoch INTEGER NOT NULL,
  stop_epoch INTEGER NOT NULL,
  tool TEXT NOT NULL,
  action_key TEXT NOT NULL UNIQUE,
  payload_digest TEXT NOT NULL,
  attempt INTEGER NOT NULL,
  parent_request TEXT REFERENCES requests(request_id),
  status TEXT NOT NULL,
  utc_day TEXT NOT NULL,
  reserved REAL NOT NULL CHECK(reserved>=0),
  actual REAL,
  receipt_digest TEXT,
  UNIQUE(run_id, action_key)
);
CREATE TABLE IF NOT EXISTS wakeups (
  version_id TEXT PRIMARY KEY REFERENCES versions(version_id),
  acknowledged INTEGER NOT NULL DEFAULT 0
);
