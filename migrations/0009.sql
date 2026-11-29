CREATE TABLE IF NOT EXISTS hosted_material (
  delivery_id TEXT PRIMARY KEY REFERENCES deliveries(delivery_id),
  parent_delivery_id TEXT NOT NULL REFERENCES deliveries(delivery_id),
  kind TEXT NOT NULL CHECK(kind IN ('eml','html','csv','txt','json','md')),
  source_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  content_digest TEXT NOT NULL,
  content TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS hosted_material_immutable_update
BEFORE UPDATE ON hosted_material
BEGIN SELECT RAISE(ABORT, 'immutable hosted material'); END;
CREATE TRIGGER IF NOT EXISTS hosted_material_immutable_delete
BEFORE DELETE ON hosted_material
BEGIN SELECT RAISE(ABORT, 'immutable hosted material'); END;
