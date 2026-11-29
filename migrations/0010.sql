ALTER TABLE hosted_material ADD COLUMN encoding TEXT NOT NULL DEFAULT 'utf-8'
CHECK(encoding IN ('utf-8', 'latin-1'));
