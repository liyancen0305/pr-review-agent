"""Trusted local coordinator; the sandbox receives neither this DB nor an instance.

The schema is D1-compatible. This SQLite implementation exercises transaction
semantics locally; the deployed D1 adapter still needs a real integration receipt.
"""

import json
import math
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .common import canonical, digest
from .snapshot import freeze

TERMINAL = {"DONE", "PARTIAL", "ERROR", "STOPPED", "ARCHIVE"}
TRANSITIONS = {
    "SNAPSHOT": {"STATIC", "PARTIAL", "ERROR"},
    "STATIC": {"TRIAGE", "VALIDATE", "PARTIAL", "ERROR"},
    "TRIAGE": {"INVESTIGATE", "WAIT_TOOL", "VALIDATE", "PARTIAL", "ERROR"},
    "INVESTIGATE": {"WAIT_TOOL", "VALIDATE", "PARTIAL", "ERROR"},
    "WAIT_TOOL": {"INVESTIGATE", "TRIAGE", "VALIDATE", "PARTIAL", "ERROR"},
    "VALIDATE": {"PUBLISH", "ARCHIVE", "PARTIAL", "ERROR"},
    "PUBLISH": {"DONE", "RECONCILING", "ERROR"},
    "RECONCILING": {"DONE", "ARCHIVE", "ERROR"},
    "STOPPING": {"STOPPED", "RECONCILING"},
}
TOOLS = {"read", "embed", "light", "deep", "sandbox", "write"}


class Denied(RuntimeError):
    pass


class State:
    def __init__(
        self, path, *, clock=time.time, daily_limit=8000, run_limit=500, allowed_tools=None
    ):
        self.path = str(path)
        self.clock = clock
        self.daily_limit, self.run_limit = daily_limit, run_limit
        self.allowed_tools = set(allowed_tools) if allowed_tools is not None else TOOLS - {"write"}
        self.db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        root = Path(__file__).resolve().parents[2]
        self.db.executescript((root / "migrations/0001.sql").read_text())
        self.db.executescript((root / "migrations/0001.sql").read_text())
        self.db.executescript((root / "migrations/0002.sql").read_text())
        self.db.executescript((root / "migrations/0003.sql").read_text())
        self.db.executescript((root / "migrations/0004.sql").read_text())
        self.db.executescript((root / "migrations/0005.sql").read_text())
        self.db.executescript((root / "migrations/0016.sql").read_text())

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except Denied as exc:
            self.db.execute("ROLLBACK")
            self.db.execute("BEGIN IMMEDIATE")
            self.event("denied", {"reason": str(exc)})
            self.db.execute("COMMIT")
            raise
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def event(self, kind, payload, version=None, run=None):
        previous = self.db.execute(
            "SELECT event_hash FROM events ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prev = previous[0] if previous else "0" * 64
        # SQLite REAL affinity normalizes integer clocks to floats on reload.
        # Hash exactly that representation so persistent replay uses identical bytes.
        stamp = float(self.clock())
        data = {
            "kind": kind,
            "payload": payload,
            "version_id": version,
            "run_id": run,
            "time": stamp,
            "prev_hash": prev,
        }
        self.db.execute(
            "INSERT INTO events(run_id,version_id,kind,payload,prev_hash,event_hash,time) "
            "VALUES(?,?,?,?,?,?,?)",
            (run, version, kind, canonical(payload).decode(), prev, digest(data), stamp),
        )

    def enqueue(self, pr_key, delivery, snapshot_id, *, predecessor=None, from_outbox=False):
        with self.transaction():
            if from_outbox:
                wakeup = self.db.execute(
                    "SELECT status FROM outbox WHERE delivery_id=?", (delivery,)
                ).fetchone()
                if not wakeup or wakeup["status"] not in {"pending", "consumed"}:
                    raise Denied("outbox entry was revoked or missing")
                self.db.execute(
                    "UPDATE outbox SET status='consumed',attempts=attempts+1 "
                    "WHERE delivery_id=? AND status='pending'",
                    (delivery,),
                )
            if self.db.execute("SELECT stopped FROM control").fetchone()[0]:
                raise Denied("coordinator stopped")
            existing = self.db.execute(
                "SELECT * FROM versions WHERE delivery_id=?", (delivery,)
            ).fetchone()
            if existing:
                if (existing["pr_key"], existing["snapshot_id"]) != (pr_key, snapshot_id):
                    raise Denied("delivery content collision")
                return dict(existing)
            last = self.db.execute(
                "SELECT * FROM versions WHERE pr_key=? ORDER BY version_no DESC LIMIT 1", (pr_key,)
            ).fetchone()
            if predecessor is not None:
                known = self.db.execute(
                    "SELECT * FROM versions WHERE delivery_id=?", (predecessor,)
                ).fetchone()
                if (
                    not known
                    or known["pr_key"] != pr_key
                    or (last and known["version_id"] != last["version_id"])
                ):
                    raise Denied("unreconstructed predecessor; retain intake and do not dispatch")
            version = str(uuid.uuid4())
            number = last["version_no"] + 1 if last else 1
            self.db.execute(
                "INSERT INTO versions(version_id,delivery_id,pr_key,version_no,"
                "snapshot_id,predecessor) "
                "VALUES(?,?,?,?,?,?)",
                (
                    version,
                    delivery,
                    pr_key,
                    number,
                    snapshot_id,
                    last["version_id"] if last else None,
                ),
            )
            self.db.execute("INSERT INTO wakeups(version_id) VALUES(?)", (version,))
            self.event(
                "queued",
                {"delivery": delivery, "snapshot": snapshot_id, "ordinal": number},
                version,
            )
            return dict(
                self.db.execute("SELECT * FROM versions WHERE version_id=?", (version,)).fetchone()
            )

    def claim(self, pr_key, owner, ttl=30):
        if not owner or ttl <= 0 or ttl > 300:
            raise Denied("invalid lease")
        with self.transaction():
            control = self.db.execute("SELECT * FROM control").fetchone()
            if control["stopped"]:
                return None
            rows = self.db.execute(
                "SELECT * FROM versions WHERE pr_key=? ORDER BY version_no", (pr_key,)
            ).fetchall()
            row = next((r for r in rows if r["state"] not in TERMINAL), None)
            if row is None or (row["owner"] and row["lease_until"] > self.clock()):
                return None
            if row["state"] in {"STOPPING", "RECONCILING"}:
                return None
            run = row["run_id"] or str(uuid.uuid4())
            epoch = row["lease_epoch"] + 1
            status = "SNAPSHOT" if row["state"] == "QUEUED" else row["state"]
            self.db.execute(
                "UPDATE versions SET run_id=?,owner=?,lease_epoch=?,lease_until=?,"
                "stop_epoch=?,state=?,started_at=coalesce(started_at,?) "
                "WHERE version_id=?",
                (
                    run,
                    owner,
                    epoch,
                    self.clock() + ttl,
                    control["stop_epoch"],
                    status,
                    self.clock(),
                    row["version_id"],
                ),
            )
            self.db.execute(
                "UPDATE wakeups SET acknowledged=1 WHERE version_id=?", (row["version_id"],)
            )
            revoked = [
                r[0]
                for r in self.db.execute(
                    "SELECT request_id FROM requests WHERE run_id=? AND status='intent'", (run,)
                )
            ]
            self.db.execute(
                "UPDATE requests SET status='cancelled',actual=0 "
                "WHERE run_id=? AND status='intent'",
                (run,),
            )
            if revoked:
                self.event("recovery_revoked_unsent", {"requests": revoked}, row["version_id"], run)
            self.event(
                "recovered" if row["run_id"] else "claimed",
                {"owner": owner, "lease_epoch": epoch},
                row["version_id"],
                run,
            )
            return dict(
                self.db.execute(
                    "SELECT * FROM versions WHERE version_id=?", (row["version_id"],)
                ).fetchone()
            )

    def fenced(self, lease, *, allow_time_limit=False):
        current = self.db.execute(
            "SELECT * FROM versions WHERE version_id=?", (lease["version_id"],)
        ).fetchone()
        control = self.db.execute("SELECT * FROM control").fetchone()
        if (
            not current
            or current["state"] in TERMINAL
            or control["stopped"]
            or (
                current["run_id"] != lease["run_id"]
                or current["owner"] != lease["owner"]
                or current["lease_epoch"] != lease["lease_epoch"]
                or current["lease_until"] <= self.clock()
                or (not allow_time_limit and self.clock() - current["started_at"] >= 300)
                or current["stop_epoch"] != control["stop_epoch"]
                or lease["stop_epoch"] != control["stop_epoch"]
            )
        ):
            raise Denied("stale lease, stopped run or expired epoch")
        return current

    def freeze_claimed_snapshot(self, lease, repositories):
        """Bind local Git evidence to the immutable intake record for this run."""
        current = self.fenced(lease)
        intake = self.db.execute(
            "SELECT s.* FROM snapshots s JOIN deliveries d ON d.snapshot_id=s.snapshot_id "
            "WHERE d.delivery_id=? AND s.snapshot_id=? "
            "AND s.repository_id=d.repository_id AND s.pr=d.pr",
            (current["delivery_id"], current["snapshot_id"]),
        ).fetchone()
        if not intake or current["state"] != "SNAPSHOT":
            raise Denied("claimed version has no bound intake snapshot")
        repo = repositories.get(intake["repository_id"])
        if repo is None:
            raise Denied("no trusted checkout for intake repository")
        material = freeze(
            repo,
            intake["base"],
            intake["head"],
            intake["title"],
            intake["body"],
            repository_id=intake["repository_id"],
            pr=intake["pr"],
        )
        with self.transaction():
            current = self.fenced(lease)
            if current["state"] != "SNAPSHOT":
                raise Denied("run left the snapshot stage")
            self.event(
                "snapshot_materialized",
                {
                    "intake_snapshot_id": current["snapshot_id"],
                    "material_snapshot_id": material.get("snapshot_id"),
                    "coverage_gap_count": len(material["coverage_gaps"]),
                },
                current["version_id"],
                current["run_id"],
            )
        return material

    def transition(self, lease, target, reason, snapshot_id):
        with self.transaction():
            row = self.fenced(lease, allow_time_limit=target in {"PARTIAL", "ERROR"})
            if snapshot_id != row["snapshot_id"] or target not in TRANSITIONS.get(
                row["state"], set()
            ):
                raise Denied("invalid transition or input digest")
            if target in TERMINAL:
                pending = self.db.execute(
                    "SELECT count(*) FROM requests WHERE run_id=? AND status IN "
                    "('intent','sent','unknown')",
                    (row["run_id"],),
                ).fetchone()[0]
                if pending:
                    raise Denied("outstanding request prevents seal")
            self.db.execute(
                "UPDATE versions SET state=? WHERE version_id=?", (target, row["version_id"])
            )
            self.event(
                "sealed" if target in TERMINAL else "transition",
                {"from": row["state"], "to": target, "reason": reason, "snapshot": snapshot_id},
                row["version_id"],
                row["run_id"],
            )
            if target in TERMINAL:
                next_row = self.db.execute(
                    "SELECT version_id FROM versions WHERE predecessor=?", (row["version_id"],)
                ).fetchone()
                if next_row:
                    self.db.execute(
                        "UPDATE wakeups SET acknowledged=0 WHERE version_id=?", (next_row[0],)
                    )

    def reserve(self, lease, tool, payload, bound, action_key, *, parent=None):
        if tool not in self.allowed_tools:
            raise Denied("tool permission not granted by trusted coordinator")
        if (
            tool not in TOOLS
            or type(bound) not in (int, float)
            or not math.isfinite(bound)
            or bound < 0
        ):
            raise Denied("tool or reservation invalid")
        with self.transaction():
            row = self.fenced(lease)
            existing = self.db.execute(
                "SELECT * FROM requests WHERE action_key=?", (action_key,)
            ).fetchone()
            payload_digest = digest(payload)
            if existing:
                if (existing["run_id"], existing["payload_digest"], existing["tool"]) != (
                    row["run_id"],
                    payload_digest,
                    tool,
                ):
                    raise Denied("action key collision")
                return dict(existing)
            attempt = 1
            if parent:
                original = self.db.execute(
                    "SELECT * FROM requests WHERE request_id=?", (parent,)
                ).fetchone()
                if (
                    not original
                    or original["run_id"] != row["run_id"]
                    or original["attempt"] != 1
                    or (
                        original["tool"] != tool
                        or original["payload_digest"] != payload_digest
                        or original["status"] not in {"timeout", "environment_failure"}
                        or tool not in {"read", "embed", "light", "deep", "sandbox"}
                        or self.db.execute(
                            "SELECT 1 FROM requests WHERE parent_request=?", (parent,)
                        ).fetchone()
                    )
                ):
                    raise Denied("retry not authorized")
                attempt = 2
            day = datetime.fromtimestamp(self.clock(), timezone.utc).date().isoformat()
            day_total = self.db.execute(
                """SELECT
                   (SELECT coalesce(sum(coalesce(actual,reserved)),0)
                    FROM requests WHERE utc_day=?)
                   + (SELECT coalesce(sum(max(reserved,coalesce(metered,0))),0)
                      FROM hosted_provider_attempts WHERE utc_day=?)""",
                (day, day),
            ).fetchone()[0]
            run_total = self.db.execute(
                "SELECT coalesce(sum(coalesce(actual,reserved)),0) FROM requests WHERE run_id=?",
                (row["run_id"],),
            ).fetchone()[0]
            if day_total + bound > self.daily_limit or run_total + bound > self.run_limit:
                raise Denied("budget exhausted before dispatch")
            request = str(uuid.uuid4())
            self.db.execute(
                "INSERT INTO requests VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    request,
                    row["run_id"],
                    row["version_id"],
                    row["lease_epoch"],
                    row["stop_epoch"],
                    tool,
                    action_key,
                    payload_digest,
                    attempt,
                    parent,
                    "intent",
                    day,
                    bound,
                    None,
                    None,
                ),
            )
            self.event(
                "request_intent",
                {
                    "request_id": request,
                    "tool": tool,
                    "attempt": attempt,
                    "parent": parent,
                    "payload_digest": payload_digest,
                    "reserved": bound,
                },
                row["version_id"],
                row["run_id"],
            )
            return dict(
                self.db.execute("SELECT * FROM requests WHERE request_id=?", (request,)).fetchone()
            )

    def sent(self, lease, request_id):
        with self.transaction():
            row = self.fenced(lease)
            request = self.db.execute(
                "SELECT * FROM requests WHERE request_id=?", (request_id,)
            ).fetchone()
            if (
                not request
                or request["run_id"] != row["run_id"]
                or request["status"] != "intent"
                or (
                    request["lease_epoch"] != row["lease_epoch"]
                    or request["stop_epoch"] != row["stop_epoch"]
                )
            ):
                raise Denied("request cannot be sent")
            self.db.execute("UPDATE requests SET status='sent' WHERE request_id=?", (request_id,))
            self.event("request_sent", {"request_id": request_id}, row["version_id"], row["run_id"])

    def receipt(self, request_id, version_id, status, material, actual=None):
        if status not in {
            "success",
            "business_assertion_failure",
            "environment_failure",
            "timeout",
            "cancelled",
            "unknown",
        }:
            raise Denied("invalid receipt class")
        if actual is not None and (
            type(actual) not in (int, float) or not math.isfinite(actual) or actual < 0
        ):
            raise Denied("invalid usage")
        with self.transaction():
            request = self.db.execute(
                "SELECT * FROM requests WHERE request_id=?", (request_id,)
            ).fetchone()
            if not request or request["version_id"] != version_id:
                raise Denied("foreign receipt")
            receipt_digest = digest([status, material, actual])
            if request["receipt_digest"] == receipt_digest:
                return
            if request["status"] not in {"sent", "unknown"}:
                raise Denied("receipt without dispatch or conflicting result")
            self.db.execute(
                "UPDATE requests SET status=?,actual=?,receipt_digest=? WHERE request_id=?",
                (status, actual, receipt_digest, request_id),
            )
            self.event(
                "receipt",
                {
                    "request_id": request_id,
                    "status": status,
                    "receipt_digest": receipt_digest,
                    "actual": actual,
                    "unreconciled": request["reserved"] if actual is None else 0,
                },
                version_id,
                request["run_id"],
            )
            if actual is not None and actual > request["reserved"]:
                self.db.execute("UPDATE control SET stopped=1,stop_epoch=stop_epoch+1")
                self.event("metering_overrun", {"request_id": request_id, "actual": actual})

    def stop(self):
        with self.transaction():
            changed = self.db.execute(
                "UPDATE control SET stopped=1,stop_epoch=stop_epoch+1 WHERE stopped=0"
            ).rowcount
            if not changed:
                return
            self.event("stop", {"reason": "authenticated controller invocation"})

    def resume(self):
        with self.transaction():
            changed = self.db.execute(
                "UPDATE control SET stopped=0,stop_epoch=stop_epoch+1 WHERE stopped=1"
            ).rowcount
            if not changed:
                return
            self.event("resume", {"scope": "new work only; old epochs remain invalid"})

    def audit(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM events ORDER BY seq")]

    def consume_outbox(self, delivery_id):
        """Queue messages carry only an ID; all authority comes from durable intake.

        Recording the version and consuming its outbox entry are atomic.
        A missing predecessor stays pending instead of inventing commit order.
        """
        row = self.db.execute(
            "SELECT * FROM deliveries WHERE delivery_id=?", (delivery_id,)
        ).fetchone()
        if not row:
            raise Denied("unknown queue wakeup")
        payload = json.loads(row["payload"])
        predecessor = None
        if payload.get("action") == "synchronize" and payload.get("before"):
            parent = self.db.execute(
                "SELECT d.delivery_id FROM deliveries d JOIN snapshots s "
                "ON d.snapshot_id=s.snapshot_id WHERE d.repository_id=? AND d.pr=? "
                "AND s.head=? AND d.delivery_id<>? ORDER BY d.rowid DESC LIMIT 1",
                (row["repository_id"], row["pr"], payload["before"], delivery_id),
            ).fetchone()
            if not parent:
                raise Denied("unreconstructed predecessor; durable outbox remains pending")
            predecessor = parent[0]
        return self.enqueue(
            f"{row['repository_id']}/{row['pr']}",
            delivery_id,
            row["snapshot_id"],
            predecessor=predecessor,
            from_outbox=True,
        )

    def redrive(self):
        results = []
        for row in self.db.execute(
            "SELECT delivery_id FROM outbox WHERE status='pending' ORDER BY rowid"
        ).fetchall():
            try:
                results.append(self.consume_outbox(row[0]))
            except Denied:
                # Pending history is preserved, not mistaken for a successful review.
                continue
        return results

    @staticmethod
    def verify(events, expected_head=None):
        previous = "0" * 64
        for seq, event in enumerate(events, 1):
            data = {
                "kind": event["kind"],
                "payload": json.loads(event["payload"]),
                "version_id": event["version_id"],
                "run_id": event["run_id"],
                "time": event["time"],
                "prev_hash": previous,
            }
            if (
                event["seq"] != seq
                or event["prev_hash"] != previous
                or digest(data) != event["event_hash"]
            ):
                raise Denied("audit chain mismatch")
            previous = event["event_hash"]
        if expected_head is not None and previous != expected_head:
            raise Denied("audit seal mismatch")
        return previous
