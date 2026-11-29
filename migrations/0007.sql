CREATE TABLE IF NOT EXISTS hosted_sources (
  delivery_id TEXT PRIMARY KEY REFERENCES deliveries(delivery_id),
  parent_delivery_id TEXT NOT NULL REFERENCES deliveries(delivery_id),
  kind TEXT NOT NULL CHECK(kind IN ('ci_log', 'linked_issue')),
  source_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  content_digest TEXT NOT NULL,
  content TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS hosted_source_immutable_update
BEFORE UPDATE ON hosted_sources
BEGIN SELECT RAISE(ABORT, 'immutable hosted source'); END;
CREATE TRIGGER IF NOT EXISTS hosted_source_immutable_delete
BEFORE DELETE ON hosted_sources
BEGIN SELECT RAISE(ABORT, 'immutable hosted source'); END;
