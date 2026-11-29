CREATE TABLE IF NOT EXISTS hosted_provider_attempts (
  request_id TEXT PRIMARY KEY,
  delivery_id TEXT NOT NULL REFERENCES deliveries(delivery_id),
  run_id TEXT NOT NULL,
  stop_epoch INTEGER NOT NULL,
  utc_day TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('embed','light','deep')),
  payload_digest TEXT NOT NULL,
  metered REAL CHECK(metered >= 0),
  reserved INTEGER NOT NULL CHECK(reserved BETWEEN 1 AND 500)
);
CREATE INDEX IF NOT EXISTS hosted_provider_attempts_day ON hosted_provider_attempts(utc_day);
CREATE INDEX IF NOT EXISTS hosted_provider_attempts_run ON hosted_provider_attempts(run_id);
