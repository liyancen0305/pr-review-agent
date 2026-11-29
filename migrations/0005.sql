CREATE TABLE IF NOT EXISTS imported_sources (
  evidence_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL REFERENCES versions(version_id),
  snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id),
  repository_id INTEGER NOT NULL,
  installation_id INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('ci_log', 'linked_issue')),
  source_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  content_digest TEXT NOT NULL,
  content TEXT NOT NULL,
  UNIQUE(version_id, kind, source_id, revision)
);
CREATE TRIGGER IF NOT EXISTS immutable_imported_source_update BEFORE UPDATE ON imported_sources
BEGIN SELECT RAISE(ABORT, 'immutable imported source'); END;
CREATE TRIGGER IF NOT EXISTS immutable_imported_source_delete BEFORE DELETE ON imported_sources
BEGIN SELECT RAISE(ABORT, 'immutable imported source'); END;
