CREATE TABLE IF NOT EXISTS hosted_reviews (
  delivery_id TEXT PRIMARY KEY REFERENCES deliveries(delivery_id),
  run_id TEXT NOT NULL UNIQUE,
  stop_epoch INTEGER NOT NULL,
  receipt TEXT,
  receipt_digest TEXT,
  receipt_signature TEXT
);
CREATE TRIGGER IF NOT EXISTS hosted_review_finish_outbox
AFTER UPDATE OF receipt_digest ON hosted_reviews
WHEN OLD.receipt_digest IS NULL AND NEW.receipt_digest IS NOT NULL
BEGIN
  UPDATE outbox SET status='consumed', attempts=attempts+1
  WHERE delivery_id=NEW.delivery_id AND status='pending';
END;
