CREATE TABLE IF NOT EXISTS publish_permits (
  action_key TEXT PRIMARY KEY,
  version_id TEXT NOT NULL UNIQUE REFERENCES versions(version_id),
  run_id TEXT NOT NULL,
  head TEXT NOT NULL,
  candidate_tree TEXT NOT NULL,
  lease_epoch INTEGER NOT NULL,
  stop_epoch INTEGER NOT NULL,
  payload_hash TEXT NOT NULL,
  trace_prefix_hash TEXT NOT NULL,
  issued_at REAL NOT NULL,
  used_at REAL,
  remote_receipt_ref TEXT
);
