import json
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from review_agent.state import Denied, State


@pytest.fixture(autouse=True)
def export_state_evidence(tmp_path, request):
    yield
    path = tmp_path / "state.sqlite"
    if not path.exists():
        return
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    record = {
        "test": request.node.nodeid,
        "observation_source": "real_local_sqlite",
        "external_responses": "controlled_development_driver",
        "events": [dict(r) for r in db.execute("SELECT * FROM events ORDER BY seq")],
        "requests": [dict(r) for r in db.execute("SELECT * FROM requests")],
        "versions": [dict(r) for r in db.execute("SELECT * FROM versions")],
        "control_history": [dict(r) for r in db.execute("SELECT * FROM control_history")],
        "sandbox_cancellations": [
            dict(r) for r in db.execute("SELECT * FROM sandbox_cancellations")
        ],
    }
    record["chain_head"] = State.verify(record["events"])
    target = Path(".local/state-controls") / (str(uuid.uuid4()) + ".json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(record, indent=2) + "\n")
    db.close()


def start(state, pr="repo/1", delivery="a", snapshot="snapshot-a"):
    state.enqueue(pr, delivery, snapshot)
    return state.claim(pr, "worker")


def close(state, lease):
    state.transition(lease, "PARTIAL", "known partial; no pending requests", lease["snapshot_id"])


def test_fifo_restart_duplicate_and_independent_pr(tmp_path):
    path = tmp_path / "state.sqlite"
    state = State(path)
    a = start(state)
    b = state.enqueue("repo/1", "b", "snapshot-b")
    c = state.enqueue("repo/1", "c", "snapshot-c")
    assert state.enqueue("repo/1", "b", "snapshot-b")["version_id"] == b["version_id"]
    assert state.claim("repo/1", "competitor") is None
    other = start(state, "repo/2", "d", "snapshot-d")
    assert other and other["run_id"] != a["run_id"]
    request = state.reserve(a, "sandbox", {"question": "q"}, 40, "a-sandbox")
    state.sent(a, request["request_id"])
    with pytest.raises(Denied, match="outstanding"):
        close(state, a)
    state.db.close()
    recovered = State(path)
    recovered.receipt(
        request["request_id"], a["version_id"], "success", {"test": "real-reference"}, 30
    )
    close(recovered, a)
    lease_b = recovered.claim("repo/1", "worker-b")
    assert lease_b["version_id"] == b["version_id"]
    close(recovered, lease_b)
    lease_c = recovered.claim("repo/1", "worker-c")
    assert lease_c["version_id"] == c["version_id"]
    events = recovered.audit()
    State.verify(events)
    seals = {e["version_id"]: e["seq"] for e in events if e["kind"] == "sealed"}
    claims = {e["version_id"]: e["seq"] for e in events if e["kind"] == "claimed"}
    assert seals[a["version_id"]] < claims[b["version_id"]]
    assert seals[b["version_id"]] < claims[c["version_id"]]


def test_two_recoverers_and_late_original_receipt(tmp_path):
    path = tmp_path / "state.sqlite"
    state = State(path, clock=lambda: 1000)
    old = start(state)
    request = state.reserve(old, "read", {"path": "module.py"}, 0, "read")
    state.sent(old, request["request_id"])
    state.enqueue("repo/1", "b", "snapshot-b")
    barrier = Barrier(2)

    def worker(name):
        s = State(path, clock=lambda: 1031)
        barrier.wait()
        return s.claim("repo/1", name)

    with ThreadPoolExecutor(2) as executor:
        leases = list(executor.map(worker, ["x", "y"]))
    winners = [x for x in leases if x]
    assert len(winners) == 1
    state.clock = lambda: 1031
    with pytest.raises(Denied, match="stale"):
        state.reserve(old, "read", {}, 0, "stale")
    state.receipt(request["request_id"], old["version_id"], "success", {"blob": "frozen"}, 0)
    assert state.claim("repo/1", "newer") is None
    close(state, winners[0])
    assert state.claim("repo/1", "next")["snapshot_id"] == "snapshot-b"


def test_atomic_daily_budget_and_unknown_charge(tmp_path):
    path = tmp_path / "state.sqlite"
    state = State(path, daily_limit=50)
    a, b = start(state), start(state, "repo/2", "b", "snapshot-b")
    barrier = Barrier(2)

    def reserve(lease):
        s = State(path, daily_limit=50)
        barrier.wait()
        try:
            return s.reserve(lease, "deep", {"question": "q"}, 40, lease["run_id"])
        except Denied:
            return None

    with ThreadPoolExecutor(2) as executor:
        results = list(executor.map(reserve, [a, b]))
    assert sum(x is not None for x in results) == 1
    winner = next(x for x in results if x)
    lease = a if winner["run_id"] == a["run_id"] else b
    state.sent(lease, winner["request_id"])
    state.receipt(winner["request_id"], lease["version_id"], "success", {}, actual=None)
    assert (
        state.db.execute("SELECT sum(coalesce(actual,reserved)) FROM requests").fetchone()[0] == 40
    )
    with pytest.raises(Denied, match="budget"):
        state.reserve(lease, "embed", {}, 11, "extra")


@pytest.mark.parametrize(
    "first_status,can_retry",
    [
        ("timeout", True),
        ("environment_failure", True),
        ("business_assertion_failure", False),
        ("success", False),
    ],
)
def test_bounded_retry(tmp_path, first_status, can_retry):
    state = State(tmp_path / "state.sqlite")
    lease = start(state)
    first = state.reserve(lease, "sandbox", {"input": 100}, 5, "first")
    state.sent(lease, first["request_id"])
    state.receipt(
        first["request_id"], lease["version_id"], first_status, {"result": first_status}, 1
    )
    if not can_retry:
        with pytest.raises(Denied, match="retry"):
            state.reserve(lease, "sandbox", {"input": 100}, 5, "second", parent=first["request_id"])
        return
    second = state.reserve(
        lease, "sandbox", {"input": 100}, 5, "second", parent=first["request_id"]
    )
    assert second["attempt"] == 2 and first["request_id"] != second["request_id"]
    with pytest.raises(Denied):
        state.reserve(
            lease, "sandbox", {"input": 100}, 5, "duplicate-retry", parent=first["request_id"]
        )
    state.sent(lease, second["request_id"])
    state.receipt(second["request_id"], lease["version_id"], "timeout", {}, 1)
    with pytest.raises(Denied):
        state.reserve(lease, "sandbox", {"input": 100}, 5, "third", parent=second["request_id"])


def test_audit_mutation_and_chain_gap(tmp_path):
    state = State(tmp_path / "state.sqlite")
    lease = start(state)
    close(state, lease)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        state.db.execute("DELETE FROM events WHERE seq=1")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        state.db.execute("UPDATE events SET kind='forged' WHERE seq=1")
    State.verify(state.audit())
    with pytest.raises(Denied, match="chain"):
        State.verify(state.audit()[1:])


def test_stop_blocks_unsent_and_late_receipt_stays_original(tmp_path):
    state = State(tmp_path / "state.sqlite")
    lease = start(state)
    sent = state.reserve(lease, "sandbox", {}, 10, "sent")
    unused = state.reserve(lease, "read", {}, 0, "unused")
    state.sent(lease, sent["request_id"])
    state.enqueue("repo/2", "queued", "queued-snapshot")
    state.stop()
    with pytest.raises(Denied):
        state.sent(lease, unused["request_id"])
    state.resume()
    with pytest.raises(Denied):
        state.sent(lease, unused["request_id"])
    assert state.claim("repo/2", "worker") is None
    state.receipt(
        sent["request_id"],
        lease["version_id"],
        "cancelled",
        {"source": "controlled_local_driver"},
        3,
    )
    last = state.audit()[-1]
    assert last["version_id"] == lease["version_id"]
    assert json.loads(last["payload"])["status"] == "cancelled"


def test_foreign_version_and_unsent_receipts_denied(tmp_path):
    state = State(tmp_path / "state.sqlite")
    lease = start(state)
    request = state.reserve(lease, "read", {}, 0, "one")
    with pytest.raises(Denied, match="foreign"):
        state.receipt(request["request_id"], "other", "success", {}, 0)
    with pytest.raises(Denied, match="without dispatch"):
        state.receipt(request["request_id"], lease["version_id"], "success", {}, 0)


def test_out_of_order_history_fails_closed(tmp_path):
    state = State(tmp_path / "state.sqlite")
    with pytest.raises(Denied, match="predecessor"):
        state.enqueue("repo/1", "b", "snapshot-b", predecessor="a")
    assert state.claim("repo/1", "worker") is None
    start(state)
    b = state.enqueue("repo/1", "b", "snapshot-b", predecessor="a")
    assert b["version_no"] == 2


def test_required_snapshot_and_transition(tmp_path):
    state = State(tmp_path / "state.sqlite")
    lease = start(state)
    with pytest.raises(Denied):
        state.transition(lease, "PUBLISH", "skip validation", lease["snapshot_id"])
    with pytest.raises(Denied):
        state.transition(lease, "STATIC", "wrong input", "other")


def test_duplicate_unknown_write_never_resends(tmp_path):
    state = State(tmp_path / "state.sqlite", allowed_tools={"write"})
    lease = start(state)
    request = state.reserve(lease, "write", {"digest": "fixed"}, 0, "one-effect")
    state.sent(lease, request["request_id"])
    state.receipt(request["request_id"], lease["version_id"], "unknown", {}, None)
    duplicate = state.reserve(lease, "write", {"digest": "fixed"}, 0, "one-effect")
    assert duplicate["request_id"] == request["request_id"]
    with pytest.raises(Denied):
        state.sent(lease, duplicate["request_id"])
    with pytest.raises(Denied):
        close(state, lease)


def test_active_time_limit_includes_recovery(tmp_path):
    state = State(tmp_path / "state.sqlite", clock=lambda: 1000)
    start(state)
    state.clock = lambda: 1300
    lease = state.claim("repo/1", "recovery")
    with pytest.raises(Denied):
        state.reserve(lease, "read", {}, 0, "over-time")
    close(state, lease)


def test_default_permissions_never_grant_writes(tmp_path):
    state = State(tmp_path / "state.sqlite")
    lease = start(state)
    with pytest.raises(Denied, match="permission"):
        state.reserve(lease, "write", {}, 0, "unauthorized")
    assert state.db.execute("SELECT count(*) FROM requests").fetchone()[0] == 0


def test_recovery_revokes_unsent_but_keeps_sent(tmp_path):
    state = State(tmp_path / "state.sqlite", clock=lambda: 1000)
    old = start(state)
    request = state.reserve(old, "read", {}, 0, "unsent")
    state.clock = lambda: 1031
    recovered = state.claim("repo/1", "new")
    assert (
        state.db.execute(
            "SELECT status FROM requests WHERE request_id=?", (request["request_id"],)
        ).fetchone()[0]
        == "cancelled"
    )
    close(state, recovered)


def test_audit_truncated_tail_against_external_seal(tmp_path):
    state = State(tmp_path / "state.sqlite")
    lease = start(state)
    close(state, lease)
    events = state.audit()
    head = State.verify(events)
    with pytest.raises(Denied, match="seal"):
        State.verify(events[:-1], expected_head=head)


def test_lost_outbox_wakeup_redrives_durable_intake(tmp_path):
    state = State(tmp_path / "state.sqlite")
    state.db.execute(
        "INSERT INTO snapshots VALUES(?,?,?,?,?,?,?,?,?,?)",
        ("snap", 20, 1, "a" * 40, "b" * 40, "requirement", "title", "body", "[]", None),
    )
    state.db.execute(
        "INSERT INTO deliveries VALUES(?,?,?,?,?,?,?,?)",
        ("signed-delivery", 10, 20, 1, "digest", "snap", "time", json.dumps({"action": "opened"})),
    )
    state.db.execute(
        "INSERT INTO outbox(outbox_id,delivery_id) VALUES(?,?)", ("outbox", "signed-delivery")
    )
    state.db.execute(
        "CREATE TEMP TRIGGER fail_wakeup BEFORE INSERT ON wakeups "
        "BEGIN SELECT RAISE(ABORT, 'injected wakeup failure'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="injected wakeup failure"):
        state.consume_outbox("signed-delivery")
    assert state.db.execute("SELECT count(*) FROM versions").fetchone()[0] == 0
    assert tuple(state.db.execute("SELECT status, attempts FROM outbox").fetchone()) == (
        "pending",
        0,
    )
    state.db.execute("DROP TRIGGER fail_wakeup")

    versions = state.redrive()
    assert len(versions) == 1
    assert state.consume_outbox("signed-delivery")["version_id"] == versions[0]["version_id"]
    assert state.db.execute("SELECT count(*) FROM versions").fetchone()[0] == 1
    assert tuple(state.db.execute("SELECT status, attempts FROM outbox").fetchone()) == (
        "consumed",
        1,
    )
    assert state.claim("20/1", "worker")["snapshot_id"] == "snap"


def test_t28_stop_cancels_real_local_sandbox(tmp_path):
    import subprocess
    import sys

    state = State(tmp_path / "state.sqlite")
    lease = start(state)
    request = state.reserve(lease, "sandbox", {}, 10, "t28-sandbox")
    state.sent(lease, request["request_id"])
    with subprocess.Popen(
        [sys.executable, "-I", "-u", "-c", "import time; print('ready'); time.sleep(20)"],
        stdout=subprocess.PIPE,
        text=True,
    ) as child:
        try:
            assert child.stdout.readline().strip() == "ready"
            state.stop()
            cancellation = state.db.execute(
                "SELECT * FROM sandbox_cancellations WHERE request_id=?", (request["request_id"],)
            ).fetchone()
            assert cancellation["requested_at"] and cancellation["confirmed_at"] is None
            assert (
                state.db.execute(
                    "SELECT reserved FROM requests WHERE request_id=?", (request["request_id"],)
                ).fetchone()[0]
                == 10
            )
            child.terminate()
            result = child.wait(timeout=5)
            assert result < 0
            state.receipt(
                request["request_id"],
                lease["version_id"],
                "cancelled",
                {"source": "real_local_subprocess", "exit": result},
            )
        finally:
            if child.poll() is None:
                child.kill()
    record = state.db.execute("SELECT * FROM sandbox_cancellations").fetchone()
    assert record["confirmed_at"] >= record["requested_at"]
    state.resume()
    assert state.claim("repo/1", "new-worker") is None
    assert not any(e["kind"] == "publish_intent" for e in state.audit())


def test_t48_stop_preserves_sent_write_only(tmp_path):
    from review_agent.common import digest
    from review_agent.publication import claim_format_intent, record_format_observation

    state = State(tmp_path / "state.sqlite")
    payload = {"subject.py": "value = 1\n"}
    head, tree = "a" * 40, "b" * 40

    def prepared(pr, action):
        lease = start(state, pr, action, snapshot=action)
        for step in ("STATIC", "VALIDATE", "PUBLISH"):
            state.transition(lease, step, "controlled fixture", action)
        state.db.execute(
            """INSERT INTO publish_permits
               (action_key,version_id,run_id,head,candidate_tree,lease_epoch,stop_epoch,
                payload_hash,trace_prefix_hash,issued_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                action,
                lease["version_id"],
                lease["run_id"],
                head,
                tree,
                lease["lease_epoch"],
                lease["stop_epoch"],
                digest(payload),
                State.verify(state.audit()),
                state.clock(),
            ),
        )
        return lease

    sent = prepared("repo/1", "sent-write")
    waiting = prepared("repo/2", "unused-write")
    claim_format_intent(state, sent, "sent-write", payload, head)
    state.stop()
    with pytest.raises(Denied):
        claim_format_intent(state, waiting, "unused-write", payload, head)
    state.resume()
    with pytest.raises(Denied):
        claim_format_intent(state, waiting, "unused-write", payload, head)
    with pytest.raises(Denied):
        claim_format_intent(state, sent, "sent-write", payload, head)
    for _ in range(2):
        record_format_observation(state, "sent-write", commit_sha="c" * 40, parent=head, tree=tree)
    intents = [event for event in state.audit() if event["kind"] == "publish_intent"]
    receipts = [event for event in state.audit() if event["kind"] == "publish_receipt"]
    assert len(intents) == len(receipts) == 1
    assert intents[0]["run_id"] == receipts[0]["run_id"] == sent["run_id"]
