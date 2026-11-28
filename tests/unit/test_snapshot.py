import subprocess

import pytest

from review_agent.snapshot import allowed_path, freeze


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
    assert freeze(repo, base, head, "two promises", body) == record
    assert "uncommitted" not in record["sources"]["update.py"]["text"]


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
