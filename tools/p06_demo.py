"""Show a real mechanical-format commit in a disposable, keyless local repository."""

import json
import subprocess
import tempfile
from pathlib import Path

from review_agent.common import digest
from review_agent.formatting import assess, validate_candidate
from review_agent.snapshot import freeze

ROOT = Path(__file__).resolve().parents[1]


def git(repo, *args):
    return subprocess.check_output(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Local review fixture",
            "-c",
            "user.email=review@example.invalid",
            "-c",
            "core.hooksPath=/dev/null",
            *args,
        ],
        text=True,
    ).strip()


def main():
    output = ROOT / ".local"
    output.mkdir(exist_ok=True)
    location = Path(tempfile.mkdtemp(prefix="p06-format-demo-", dir=output))
    repo = location / "repo"
    repo.mkdir()
    git(repo, "init", "--quiet", "--template=")
    source = repo / "subject.py"
    original = "def square(value):\n    return value * value\n"
    source.write_text(original)
    git(repo, "add", source.name)
    git(repo, "commit", "-qm", "Base fixture", "--no-gpg-sign")
    base = git(repo, "rev-parse", "HEAD")
    source.write_text("def square( value ):\n  return value*value\n")
    git(repo, "commit", "-qam", "Formatting PR head", "--no-gpg-sign")
    head = git(repo, "rev-parse", "HEAD")
    snapshot = freeze(repo, base, head, "Formatting PR", "format only")
    ruff = ROOT / ".venv/bin/ruff"
    proposal = assess(snapshot, repo, ruff)
    payload = validate_candidate(snapshot, repo, ruff, proposal["files"])
    if proposal["files"] != {source.name: original}:
        raise RuntimeError("unexpected format delta")
    source.write_text(original)
    git(repo, "commit", "-qam", "Apply verified fixture formatting", "--no-gpg-sign")
    commit = git(repo, "rev-parse", "HEAD")
    tree = git(repo, "rev-parse", "HEAD^{tree}")
    if git(repo, "rev-parse", "HEAD^") != head or tree != git(repo, "rev-parse", base + "^{tree}"):
        raise RuntimeError("temporary commit disagrees with verified candidate")
    record = {
        "observation_source": "real_local_git",
        "format_model_calls": 0,
        "base": base,
        "head": head,
        "temporary_commit": commit,
        "tree": tree,
        "payload_hash": payload,
        "format_paths": [source.name],
    }
    trace = location / "format.json"
    trace.write_text(json.dumps(record | {"trace_digest": digest(record)}, indent=2) + "\n")
    print(json.dumps({"trace": str(trace), "temporary_commit": commit}))


if __name__ == "__main__":
    main()
