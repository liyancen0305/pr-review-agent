ALTER TABLE hosted_reviews ADD COLUMN lease_until INTEGER;
CREATE TABLE IF NOT EXISTS hosted_expired_attempts (
  run_id TEXT PRIMARY KEY,
  delivery_id TEXT NOT NULL REFERENCES deliveries(delivery_id),
  stop_epoch INTEGER NOT NULL,
  lease_until INTEGER
);
CREATE TRIGGER IF NOT EXISTS hosted_review_keep_expired_attempt
AFTER UPDATE OF run_id ON hosted_reviews
WHEN OLD.run_id <> NEW.run_id
BEGIN
  INSERT INTO hosted_expired_attempts VALUES(OLD.run_id, OLD.delivery_id, OLD.stop_epoch, OLD.lease_until);
END;
