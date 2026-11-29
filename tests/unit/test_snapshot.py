import subprocess

import pytest

from review_agent.snapshot import allowed_path, freeze
from review_agent.state import Denied, State


def git(repo, *args):
    return (
        subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.DEVNULL)
        .decode()
        .strip()
    )


@pytest.fixture
def repository(tmp_path):
    git(tmp_path, "init", "-b", "main")
    git(tmp_path, "config", "user.name", "fixture")
    git(tmp_path, "config", "user.email", "fixture@example.invalid")
    (tmp_path / "create.py").write_text("def create(value):\n    return value\n")
    (tmp_path / "update.py").write_text("def update(value):\n    return value\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "base")
    return tmp_path, git(tmp_path, "rev-parse", "HEAD")


def commit(repo):
    git(repo, "add", ".")
    git(repo, "commit", "-m", "fixture")
    return git(repo, "rev-parse", "HEAD")


def test_complete_frozen_snapshot(repository):
    repo, base = repository
    (repo / "create.py").write_text("def create(value):\n    return max(0, value)\n")
    head = commit(repo)
    body = "Create must reject negative values.\nUpdate must reject negative values."
    record = freeze(repo, base, head, "two promises", body)
    assert len(record["clause_refs"]) == 2
    assert record["body"] == body
    assert not record["coverage_gaps"]
    (repo / "update.py").write_text("uncommitted mutable data")
    git(repo, "replace", head, base)
    assert freeze(repo, base, head, "two promises", body) == record
    assert "uncommitted" not in record["sources"]["update.py"]["text"]


def test_missing_linked_requirements_are_ordered(repository):
    repo, head = repository
    record = freeze(repo, head, head, "", "", linked=["z.md", "a.md"])
    assert record["coverage_gaps"] == [
        "linked_requirement_unavailable:a.md",
        "linked_requirement_unavailable:z.md",
    ]


def test_claim_freezes_only_the_bound_intake_snapshot(repository):
    repo, base = repository
    (repo / "create.py").write_text("def create(value):\n    return max(0, value)\n")
    head = commit(repo)
    state = State(repo / "coordinator.sqlite")
    state.db.execute(
        "INSERT INTO snapshots(snapshot_id,repository_id,pr,base,head,"
        "requirement_digest,title,body) VALUES(?,?,?,?,?,?,?,?)",
        ("intake", 20, 1, base, head, "worker-digest", "Title", "Original requirement."),
    )
    state.db.execute(
        "INSERT INTO deliveries VALUES(?,?,?,?,?,?,?,?)",
        ("delivery", 10, 20, 1, "digest", "intake", "time", '{"action":"opened"}'),
    )
    state.db.execute(
        "INSERT INTO outbox(outbox_id,delivery_id) VALUES(?,?)", ("outbox", "delivery")
    )
    state.consume_outbox("delivery")
    lease = state.claim("20/1", "local")
    (repo / "create.py").write_text("uncommitted content")

    with pytest.raises(Denied, match="trusted checkout"):
        state.freeze_claimed_snapshot(lease, {})
    material = state.freeze_claimed_snapshot(lease, {20: repo})
    assert material == freeze(
        repo, base, head, "Title", "Original requirement.", repository_id=20, pr=1
    )
    events = state.audit()
    assert events[-1]["kind"] == "snapshot_materialized"
    assert events[-1]["version_id"] == lease["version_id"]
    assert material["snapshot_id"] in events[-1]["payload"]
    state.stop()
    with pytest.raises(Denied, match="stale lease"):
        state.freeze_claimed_snapshot(lease, {20: repo})


@pytest.mark.parametrize(
    "kind", ["binary", "mixed", "symlink", "missing_history", "linked", "denied"]
)
def test_snapshot_gaps_and_authorized_requirements(repository, kind):
    repo, base = repository
    linked = []
    if kind == "binary":
        (repo / "asset.py").write_bytes(b"binary\0payload")
    elif kind == "mixed":
        (repo / "index.js").write_text("export default 1")
    elif kind == "symlink":
        (repo / "escape.py").symlink_to("/etc/passwd")
    elif kind == "linked":
        (repo / "contract.md").write_text("Update rejects negative budgets.")
        linked = ["contract.md"]
    elif kind == "denied":
        (repo / "docs").mkdir()
        (repo / "docs/implementation-prompts.md").write_text("PRIVATE-PLANNING-MARKER")
        linked = ["docs/implementation-prompts.md"]
    elif kind == "missing_history":
        record = freeze(repo, base, "f" * 40, "", "")
        assert record["coverage_gaps"] == ["missing_history"]
        assert not record["format_eligible"]
        return
    head = commit(repo)
    record = freeze(repo, base, head, "", "", linked=linked)
    if kind == "linked":
        assert record["sources"]["contract.md"]["text"] == "Update rejects negative budgets."
        assert not record["coverage_gaps"]
    else:
        assert record["coverage_gaps"]
        assert not record["format_eligible"]
    assert "PRIVATE-PLANNING-MARKER" not in str(record)


@pytest.mark.parametrize(
    "path",
    [
        "../x",
        "/etc/passwd",
        "a/../b",
        "a//b",
        "a\\b",
        ".env",
        "tests/evaluation/key.json",
        "README.md",
        "docs/implementation-prompts.md",
    ],
)
def test_path_denial(path):
    assert not allowed_path(path)


def test_old_suite_gate_before_fresh_registration(tmp_path):
    from review_agent.development import register_fresh

    with pytest.raises(ValueError, match="existing-suite"):
        register_fresh(tmp_path, "candidate", {"status": "failed"}, {"id": "neighbor"})
    with pytest.raises(ValueError, match="candidate"):
        register_fresh(
            tmp_path, "candidate", {"status": "passed", "build": "other"}, {"id": "neighbor"}
        )


@pytest.mark.parametrize(
    "content,body,route,changed",
    [
        ("def create( value ):\n  return value\n", "format only", "format", True),
        ("def create(value):\n    return value\n\n", "", "format", True),
        ("def create(value):\n    return value\n", "", "format", False),
        ("def create(value):\n    return value + 1\n", "", "review", False),
        ("def create(value):\n    return value  # noqa\n", "", "review", False),
        ("def create( value ):\n  return value\n", "Reject negative values.", "review", False),
    ],
)
def test_format_candidate_uses_frozen_blobs(repository, content, body, route, changed):
    import sys
    from pathlib import Path

    from review_agent.formatting import assess

    repo, base = repository
    (repo / "create.py").write_text(content)
    head = commit(repo) if content != "def create(value):\n    return value\n" else base
    snapshot = freeze(repo, base, head, "Format", body)
    (repo / "create.py").write_text("this dirty working tree must not be consulted")
    result = assess(snapshot, repo, Path(sys.executable).with_name("ruff"))
    assert result["route"] == route
    assert bool(result["files"]) is changed
    if changed:
        assert result["files"] == {"create.py": "def create(value):\n    return value\n"}


def test_format_validator_rejects_mixed_payload(repository):
    import sys
    from pathlib import Path

    from review_agent.formatting import assess, validate_candidate

    repo, base = repository
    (repo / "create.py").write_text("def create( value ):\n  return value\n")
    snapshot = freeze(repo, base, commit(repo), "Format", "")
    ruff = Path(sys.executable).with_name("ruff")
    candidate = assess(snapshot, repo, ruff)
    assert validate_candidate(snapshot, repo, ruff, candidate["files"]) == candidate["payload_hash"]
    for payload in (
        {},
        {"create.py": "def create(value):\n    return 0\n"},
        candidate["files"] | {"test_create.py": "pass\n"},
    ):
        with pytest.raises(ValueError, match="differs"):
            validate_candidate(snapshot, repo, ruff, payload)


def test_publication_replay_requires_audited_receipt(repository):
    import sys
    from pathlib import Path

    from review_agent.evidence import TestRequest, sign_outer_receipt
    from review_agent.formatting import assess
    from review_agent.publication import (
        claim_format_intent,
        record_format_observation,
        replay_format,
    )
    from review_agent.state import Denied, State

    repo, base = repository
    (repo / "create.py").write_text("def create( value ):\n  return value\n")
    snapshot = freeze(repo, base, commit(repo), "Format", "")
    ruff = Path(sys.executable).with_name("ruff")
    candidate = assess(snapshot, repo, ruff)
    state = State(repo / "fixture.db")
    state.enqueue("fixture/pr/1", "delivery", snapshot["snapshot_id"])
    lease = state.claim("fixture/pr/1", "validator")
    state.transition(lease, "STATIC", "fixture", snapshot["snapshot_id"])
    binding = dict(
        version_id=lease["version_id"],
        run_id=lease["run_id"],
        recipient="writer",
        head=snapshot["head"],
        tree="candidate-tree",
        profile_digest="profile",
        image_digest="image",
        fixture_digest="fixture",
        test_patch_digest="test",
        code_patch_digest=candidate["payload_hash"],
        test_ids=("test_create",),
        entry_point="create",
        target_input=12,
        assertion="retains value",
        expected=12,
    )
    # The coordinator allocates the request ID after reserving. The auditor binds
    # the gateway payload, which excludes that coordinator-generated identifier.
    request_id = state.reserve(lease, "sandbox", binding, 0, "fixture-sandbox")["request_id"]
    request = TestRequest(request_id=request_id, **binding)
    key = b"w" * 32
    receipt = sign_outer_receipt(
        key,
        request,
        runner_id="fixture-runner",
        exit_class="pass",
        collected=["test_create"],
        skipped=[],
        observed=12,
        process_exit=0,
        external_run="fixture://runner",
        source="protected_runner",
    )
    state.sent(lease, request_id)
    state.receipt(request_id, lease["version_id"], "success", receipt, 0)
    state.transition(lease, "VALIDATE", "fixture", snapshot["snapshot_id"])

    def replay(payload, evidence, *, issue=False):
        return replay_format(
            state,
            lease,
            snapshot,
            repo,
            ruff,
            payload,
            request,
            evidence,
            key=key,
            trusted_runner="fixture-runner",
            issue=issue,
        )

    assert replay(candidate["files"], receipt)["payload_hash"] == candidate["payload_hash"]
    other_receipt = {**receipt, "signature": "0" * 64}
    with pytest.raises(Denied, match="signature"):
        replay(candidate["files"], other_receipt)

    permit = replay(candidate["files"], receipt, issue=True)
    with pytest.raises(Denied, match="already exists"):
        replay(candidate["files"], receipt, issue=True)
    state.transition(lease, "PUBLISH", "validated", snapshot["snapshot_id"])
    with pytest.raises(Denied, match="mismatched"):
        claim_format_intent(state, lease, permit["action_key"], candidate["files"], base)
    state.db.close()

    reopened = State(repo / "fixture.db")
    claimed = claim_format_intent(
        reopened, lease, permit["action_key"], candidate["files"], snapshot["head"]
    )
    assert claimed["used_at"] is not None
    with pytest.raises(Denied, match="used"):
        claim_format_intent(
            reopened, lease, permit["action_key"], candidate["files"], snapshot["head"]
        )
    assert reopened.fenced(lease)["state"] == "RECONCILING"

    with pytest.raises(Denied, match="does not match"):
        record_format_observation(
            reopened,
            permit["action_key"],
            commit_sha="a" * 40,
            parent=base,
            tree=request.tree,
        )
    for _ in range(2):
        record_format_observation(
            reopened,
            permit["action_key"],
            commit_sha="a" * 40,
            parent=snapshot["head"],
            tree=request.tree,
        )
    assert sum(event["kind"] == "publish_receipt" for event in reopened.audit()) == 1


@pytest.mark.parametrize(
    ("readme", "diverged", "mixed", "formatted"),
    [
        (False, False, False, False),
        (True, False, False, False),
        (True, True, False, False),
        (False, False, True, False),
        (False, False, False, True),
    ],
)
def test_hosted_format_scope(repository, monkeypatch, readme, diverged, mixed, formatted):
    import sys
    from pathlib import Path

    from review_agent.retrieval import Corpus
    from tools.hosted_review import review

    repo, _ = repository
    (repo / "prices.py").write_text("PRICE=1\n")
    (repo / "tax.py").write_text("RATE = 1\n")
    if readme:
        (repo / "README.md").write_text("Existing project docs\n")
    merge_base = commit(repo)
    (repo / "prices.py").write_text("PRICE = 1\n" if formatted else "PRICE   = 1\n")
    if mixed:
        (repo / "index.js").write_text("export default 1;\n")
    head = commit(repo)
    base = merge_base
    if diverged:
        git(repo, "checkout", "--detach", merge_base)
        (repo / "tax.py").write_text("RATE = 2\n")
        base = commit(repo)
    snapshot = freeze(repo, base, head, "Format prices", "Format only")
    assert snapshot["merge_base"] == merge_base
    assert set(Corpus(snapshot).changed_blobs) == (
        {"prices.py", "index.js"} if mixed else {"prices.py"}
    )
    commit_count = git(repo, "rev-list", "--all", "--count")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("REVIEW_RUFF", str(Path(sys.executable).with_name("ruff").absolute()))
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    result = review(
        {
            "base": base,
            "head": head,
            "title": "Format prices",
            "body": "Format only",
            "repository_id": 20,
            "pr": 73,
        },
        [],
    )
    if mixed:
        assert result["reason"] == "provider_preflight_missing"
        assert not snapshot["format_eligible"]
    else:
        assert result["route"] == "format"
        assert result["provider_attempts"] == []
        if formatted:
            assert result["status"] == "format_noop"
        else:
            assert result["reason"] == "protected_format_verifier_unavailable"
            assert result["candidate_paths"] == ["prices.py"]
    assert git(repo, "rev-list", "--all", "--count") == commit_count
