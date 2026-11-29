CREATE TABLE IF NOT EXISTS hosted_author_writes (
  delivery_id TEXT PRIMARY KEY REFERENCES deliveries(delivery_id),
  payload_digest TEXT NOT NULL,
  writer_run_id TEXT NOT NULL,
  stop_epoch INTEGER NOT NULL,
  github_review_id INTEGER UNIQUE
);
