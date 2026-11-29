CREATE TABLE IF NOT EXISTS hosted_stop_probes (
  run_id TEXT PRIMARY KEY,
  delivery_id TEXT NOT NULL REFERENCES deliveries(delivery_id),
  start_epoch INTEGER NOT NULL,
  receipt TEXT,
  receipt_digest TEXT,
  receipt_signature TEXT
);
