CREATE TABLE IF NOT EXISTS control_history (
  stop_epoch INTEGER PRIMARY KEY,
  stopped INTEGER NOT NULL,
  recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sandbox_cancellations (
  request_id TEXT PRIMARY KEY REFERENCES requests(request_id),
  stop_epoch INTEGER NOT NULL,
  requested_at TEXT NOT NULL,
  confirmed_at TEXT
);
CREATE TRIGGER IF NOT EXISTS record_control_epoch
AFTER UPDATE OF stop_epoch ON control
WHEN NEW.stop_epoch != OLD.stop_epoch
BEGIN
  INSERT INTO control_history VALUES (NEW.stop_epoch, NEW.stopped, strftime('%Y-%m-%dT%H:%M:%fZ','now'));
END;
CREATE TRIGGER IF NOT EXISTS revoke_pending_work
AFTER UPDATE OF stop_epoch ON control
WHEN NEW.stopped = 1 AND NEW.stop_epoch != OLD.stop_epoch
BEGIN
  INSERT OR IGNORE INTO sandbox_cancellations (request_id,stop_epoch,requested_at)
    SELECT request_id, NEW.stop_epoch, strftime('%Y-%m-%dT%H:%M:%fZ','now')
    FROM requests WHERE tool='sandbox' AND status IN ('sent','unknown');
  UPDATE requests SET status='cancelled',actual=0 WHERE status='intent';
  UPDATE outbox SET status='cancelled' WHERE status='pending';
  UPDATE versions SET state=CASE WHEN EXISTS (
    SELECT 1 FROM requests WHERE requests.version_id=versions.version_id
      AND status IN ('sent','unknown')
  ) THEN 'STOPPING' ELSE 'STOPPED' END
  WHERE state NOT IN ('DONE','PARTIAL','ERROR','STOPPED','ARCHIVE','RECONCILING');
END;
CREATE TRIGGER IF NOT EXISTS hold_intake_during_stop
AFTER INSERT ON outbox
WHEN (SELECT stopped FROM control WHERE singleton=1) = 1 AND NEW.status = 'pending'
BEGIN
  UPDATE outbox SET status='cancelled' WHERE outbox_id=NEW.outbox_id;
END;
CREATE TRIGGER IF NOT EXISTS settle_stopped_run
AFTER UPDATE OF status ON requests
WHEN NEW.status NOT IN ('intent','sent','unknown')
BEGIN
  UPDATE versions SET state='STOPPED'
    WHERE version_id=NEW.version_id AND state='STOPPING'
      AND NOT EXISTS (SELECT 1 FROM requests WHERE version_id=NEW.version_id
        AND status IN ('intent','sent','unknown'));
  UPDATE sandbox_cancellations SET confirmed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
    WHERE request_id=NEW.request_id AND NEW.status='cancelled' AND OLD.status IN ('sent','unknown');
END;
