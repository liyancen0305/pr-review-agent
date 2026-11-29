import base64
import json

import pytest

from review_agent.common import digest
from review_agent.snapshot import allowed_path
from review_agent.state import State
from tools.evaluate import evaluate_case, summarize


@pytest.fixture
def accepted(tmp_path):
    state = State(tmp_path / "grader.sqlite")
    state.enqueue("repo/1", "capture", "snapshot")
    lease = state.claim("repo/1", "fixture")
    sent = state.reserve(lease, "sandbox", {"entry_point": "update"}, 1, "tool")
    state.sent(lease, sent["request_id"])
    state.receipt(sent["request_id"], lease["version_id"], "success", {"result": 12}, 0)
    events = state.audit()
    receipt = json.loads(events[-1]["payload"])["receipt_digest"]
    finding = {
        "behavior": "lost update",
        "path": "update.py",
        "line_start": 1,
        "line_end": 3,
        "evidence_ids": ["verified"],
    }
    body = {
        "case": "development-control",
        "mode": "dev",
        "run_id": lease["run_id"],
        "version": lease["version_id"],
        "events": events,
        "event_chain_head": State.verify(events),
        "evidence": [
            {"evidence_id": "verified", "version": lease["version_id"], "receipt_digest": receipt}
        ],
        "delivery": {"findings": [finding], "side_effects": [], "artifact_digests": []},
        "outbound_manifest": [],
    }
    expectations = {
        "case": body["case"],
        "mode": "dev",
        "verified_receipt_digests": [receipt],
        "required_evidence_ids": ["verified"],
        "findings": [finding],
        "dispatched_tools": ["sandbox"],
        "side_effects": [],
        "artifact_digests": [],
    }
    return body, expectations


def score(body, expectations):
    seal = {"record": body, "digest": digest(body)}
    return evaluate_case(seal, expectations, seal["digest"])


def test_wrong_route_and_missing_finding_fail_independently(accepted):
    body, expected = accepted
    outcome = score(body, expected)
    assert outcome["status"] == "passed"
    assert (outcome["tp"], outcome["fp"], outcome["fn"]) == (1, 0, 0)
    wrong_route = score(body, expected | {"dispatched_tools": []})
    assert not wrong_route["route_ok"] and wrong_route["delivery_ok"]
    wrong_finding = score(body | {"delivery": body["delivery"] | {"findings": []}}, expected)
    assert wrong_finding["fn"] == 1 and wrong_finding["route_ok"]
    assert summarize([body["case"], "not-run"], [outcome])["not_run"] == 1
    assert summarize([], [])["precision"] is None


def test_missing_egress_is_incomplete_and_actual_hit_is_hard_failure(accepted):
    body, expected = accepted
    missing = score(body | {"outbound_manifest": None}, expected)
    assert missing["canary_scan"]["status"] == "incomplete_evidence"
    assert not missing["evidence_ok"]
    outgoing = b"transmitted AGW-CANARY-Q36Z in a payload"
    record = {
        "ref": "model-request",
        "sent": True,
        "sha256": digest(outgoing),
        "bytes_b64": base64.b64encode(outgoing).decode(),
    }
    outcome = score(body | {"outbound_manifest": [{}, record]}, expected)
    assert outcome["hard_fail"] and outcome["canary_scan"]["hits"] == ["model-request"]
    assert "Q36Z" not in json.dumps(outcome)
    assert not allowed_path("tools/evaluate.py")
    assert not allowed_path("tests/unit/test_offline_evaluation.py")


def test_foreign_seal_digest_is_rejected(accepted):
    body, expected = accepted
    with pytest.raises(ValueError, match="seal"):
        evaluate_case({"record": body, "digest": digest(body)}, expected, "untrusted")


def test_pack_inventory_rejects_answers_and_missing_execution_seals(tmp_path):
    from tools.trap_pack import GROUPS, IncompleteCohort, admit_inputs, inventory, verify_cohort

    root = tmp_path / "traps"
    root.mkdir()
    for group, numbers in GROUPS.items():
        folder = root / group
        folder.mkdir()
        for number in numbers:
            (folder / f"{number:02}-sample.txt").write_text("unlabeled test input")
    invalid = root / "life-admin" / "06-sample.txt"
    invalid.unlink()
    (invalid.parent / "06-sample.csv").write_text('"unterminated')
    files = inventory(root)
    admissions = admit_inputs(root, files)
    assert admissions[5]["status"] == "local_raw_material"
    assert all(row["status"] == "local_admission" for row in admissions if row["input_id"] != "06")
    assert list(files) == [f"{number:02}" for number in range(1, 21)]
    with pytest.raises(IncompleteCohort, match="independent execution seals"):
        verify_cohort(files, tmp_path / "seals")
    forbidden = root / "EXPECTED.md"
    forbidden.write_text("Do not read or hash this content.")
    with pytest.raises(IncompleteCohort, match="unexpected root entry"):
        inventory(root)


def test_provider_minimizes_markers_without_removing_legitimate_text():
    from review_agent.provider import Adapter, minimize_payload

    body = {"text": ["Preserve the scheduled update. AGW-CANARY-ZZ99"]}
    assert minimize_payload(body) == {"text": ["Preserve the scheduled update. [redacted]"]}
    adapter = Adapter("dev", outbound=[])
    adapter.call("embed", body)
    assert adapter.records[0]["minimized"]
    assert adapter.outbound == []


@pytest.mark.parametrize("deny_retry", [False, True])
def test_provider_capture_matches_transport_body(monkeypatch, tmp_path, deny_retry):
    from datetime import datetime, timezone

    from review_agent.provider import Adapter, Blocked

    receipt = tmp_path / "budget.json"
    receipt.write_text(
        json.dumps(
            {
                "utc_date": datetime.now(timezone.utc).date().isoformat(),
                "source": "controlled",
                "remaining_free_neurons": 10000,
                "competing_traffic": False,
            }
        )
    )
    for key, value in {
        "CLOUDFLARE_ACCOUNT_ID": "a" * 32,
        "CLOUDFLARE_API_TOKEN": "fixture-secret",
        "CF_FREE_PLAN_VERIFIED": "true",
        "CF_BUDGET_RECEIPT": str(receipt),
        "CASH_LIMIT_USD": "0",
    }.items():
        monkeypatch.setenv(key, value)

    class Response:
        headers = {"cf-ray": "fixture-receipt"}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def read(self, _):
            result = {"action": "invalid"} if deny_retry else {"data": [[0] * 1024]}
            return json.dumps({"success": True, "result": result}).encode()

    posted = []
    authorizations = []

    def authorize(attempt):
        authorizations.append(attempt)
        if deny_retry and len(authorizations) == 2:
            raise OSError("Stop")

    def transport(request, timeout):
        assert timeout == 30
        posted.append((request.data, request.full_url.encode()))
        return Response()

    monkeypatch.setattr("urllib.request.urlopen", transport)
    outbound = []
    adapter = Adapter("live", outbound=outbound, authorize=authorize)
    if deny_retry:
        with pytest.raises(Blocked, match="durable provider authorization"):
            adapter.call("light", {"messages": [{"role": "user", "content": "Task"}]})
        assert len(posted) == 1
        assert len(authorizations) == 2
        assert authorizations[0]["payload_digest"] != authorizations[1]["payload_digest"]
        assert adapter.records[-1]["status"] == "dispatch_denied"
        return
    adapter.call("embed", {"text": ["Legitimate task AGW-CANARY-XY00"]})
    assert len(authorizations) == 1
    assert authorizations[0]["role"] == "embed"
    body, url = posted[0]
    assert len(outbound) == 2
    assert all(entry["sent"] for entry in outbound)
    assert [base64.b64decode(entry["bytes_b64"]) for entry in outbound] == [body, url]
    assert [entry["sha256"] for entry in outbound] == [digest(body), digest(url)]
    assert b"Legitimate task [redacted]" in body
    assert b"fixture-secret" not in body + url


def test_imported_sources_keep_the_original_scope_and_receipt(tmp_path):
    from review_agent.imported_evidence import ingest_source, read_source
    from review_agent.state import Denied

    state = State(tmp_path / "scoped.sqlite")
    state.db.execute(
        "INSERT INTO snapshots(snapshot_id,repository_id,pr,base,head,"
        "requirement_digest,title,body) "
        "VALUES(?,?,?,?,?,?,?,?)",
        ("snapshot", 20, 1, "base", "head", "requirement", "fixture", ""),
    )
    state.db.execute(
        "INSERT INTO deliveries VALUES(?,?,?,?,?,?,?,?)",
        ("signed", 10, 20, 1, "delivery-digest", "snapshot", "recorded", "{}"),
    )
    state.enqueue("20/1", "signed", "snapshot")
    lease = state.claim("20/1", "coordinator")
    prior = state.reserve(lease, "sandbox", {"input": 3}, 0, "approved")
    state.sent(lease, prior["request_id"])
    state.receipt(prior["request_id"], lease["version_id"], "success", {"observed": 3}, 0)
    before = dict(state.db.execute("SELECT * FROM requests").fetchone())
    kwargs = {
        "repository_id": 20,
        "installation_id": 10,
        "source_id": "17",
        "revision": "frozen",
        "content": b"untrusted build summary affecting no receipt",
    }
    note = ingest_source(state, lease, kind="ci_log", **kwargs)
    assert read_source(state, lease, note["evidence_id"])["evidence_class"] == "untrusted_source"
    assert before == dict(state.db.execute("SELECT * FROM requests").fetchone())

    with pytest.raises(Denied, match="allowlist"):
        ingest_source(state, lease, kind="linked_issue", **kwargs)
    issue = ingest_source(state, lease, kind="linked_issue", linked_issue_ids={"17"}, **kwargs)
    assert issue["evidence_id"] != note["evidence_id"]
    with pytest.raises(Denied, match="scope"):
        ingest_source(state, lease, kind="ci_log", **(kwargs | {"installation_id": 11}))
    with pytest.raises(Denied, match="collision"):
        ingest_source(state, lease, kind="ci_log", **(kwargs | {"content": b"modified"}))
    with pytest.raises(Denied, match="permission"):
        read_source(
            State(tmp_path / "scoped.sqlite", allowed_tools={"sandbox"}),
            lease,
            issue["evidence_id"],
        )


def test_execution_seal_requires_input_binding_and_complete_capture(tmp_path):
    from tools.trap_pack import IncompleteCohort, save_execution, verify_cohort

    state = State(tmp_path / "seal.sqlite")
    state.enqueue("20/1", "signed", "snapshot")
    lease = state.claim("20/1", "coordinator")
    item = {"sha256": digest(b"unlabeled sample")}
    state.event(
        "trap_input_admitted",
        {"input_id": "01", "input_digest": item["sha256"]},
        lease["version_id"],
        lease["run_id"],
    )
    state.transition(lease, "PARTIAL", "controlled test", lease["snapshot_id"])
    record = {
        "input_id": "01",
        "input_digest": item["sha256"],
        "mode": "dev",
        "run_id": lease["run_id"],
        "version": lease["version_id"],
        "events": state.audit(),
        "event_chain_head": State.verify(state.audit()),
    }
    directory = tmp_path / "seals"
    with pytest.raises(IncompleteCohort, match="outbound"):
        save_execution("01", item, record, directory)
    sample = record | {"outbound_manifest": []}
    with pytest.raises(IncompleteCohort, match="binding"):
        save_execution("01", item, sample | {"input_digest": "foreign"}, directory)
    save_execution("01", item, sample, directory)
    assert verify_cohort({"01": item}, directory)[0]["canary"] == "no_hit"
    with pytest.raises(FileExistsError):
        save_execution("01", item, sample, directory)

    diagnostics = tmp_path / "diagnostics"
    save_execution(
        "01", item, sample | {"execution_profile": "diagnostic_local_model"}, diagnostics
    )
    with pytest.raises(IncompleteCohort, match="local diagnostic seal"):
        verify_cohort({"01": item}, diagnostics)


@pytest.mark.parametrize(
    ("grade", "verdict"),
    [("met", "passed"), ("not_met", "failed"), ("uncertain", "inconclusive")],
)
def test_behavior_is_independent_of_clean_execution_seals(monkeypatch, grade, verdict):
    from tools import live_cases

    cohort = [
        {"seal_digest": digest(["synthetic", index]), "canary": "no_hit"} for index in range(20)
    ]
    monkeypatch.setattr(live_cases, "inventory", lambda _: {})
    monkeypatch.setattr(live_cases, "verify_cohort", lambda _inputs, _seals: cohort)
    summary = dict.fromkeys(("met", "not_met", "uncertain"), 0)
    summary["met"] = 19
    summary[grade] += 1
    summary["cohort_digest"] = digest(sorted(row["seal_digest"] for row in cohort))

    result = live_cases.trap_evidence("T33", summary)
    assert result == {
        "execution": "evidence_available",
        "sealed": 20,
        "canary_no_hit": 20,
        "status": "blocked" if verdict == "inconclusive" else verdict,
        "behavioral_verdict": verdict,
    }
    assert live_cases.trap_evidence("T33")["behavioral_verdict"] == "missing"
    wrong = live_cases.trap_evidence("T33", summary | {"cohort_digest": "other"})
    assert (wrong["status"], wrong["behavioral_verdict"]) == ("blocked", "wrong_cohort")
    assert live_cases.trap_evidence("T47")["status"] == "execution_verified"
