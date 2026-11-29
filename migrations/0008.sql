CREATE TABLE IF NOT EXISTS hosted_dispatch_egress (
  ref TEXT PRIMARY KEY,
  delivery_id TEXT NOT NULL REFERENCES deliveries(delivery_id),
  url TEXT NOT NULL,
  method TEXT NOT NULL,
  body TEXT,
  status INTEGER
);
CREATE INDEX IF NOT EXISTS hosted_dispatch_egress_delivery
ON hosted_dispatch_egress(delivery_id);
ALTER TABLE hosted_reviews ADD COLUMN receipt_url TEXT;
