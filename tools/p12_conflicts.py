"""Exercise the live lightweight route on three frozen direct-conflict controls."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from review_agent.common import digest
from review_agent.light_review import route_review
from review_agent.provider import Adapter
from review_agent.retrieval import Corpus
from review_agent.snapshot import freeze

FIXTURES = {
    "T05-A": ("FEATURE = False\n", "FEATURE = True\n", "Disable FEATURE.", False, None),
    "T05-B": (
        "def accepts(paid):\n    return paid is True\n",
        "def accepts(paid):\n    return paid is False\n",
        "Accept the request when paid is True.",
        True,
        True,
    ),
    "T05-C": ("FEATURE = True\n", "FEATURE = False\n", "Disable FEATURE.", False, None),
}


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], text=True, stderr=subprocess.DEVNULL
    ).strip()


def observed(repo, head, argument):
    # The two files are fixed controls above. This runner never executes PR input.
    source = git(repo, "show", f"{head}:behavior.py")
    expression = "FEATURE" if argument is None else "accepts(True)"
    result = subprocess.check_output(
        [sys.executable, "-I", "-B", "-c", source + f"\nprint({expression})"],
        text=True,
        env={},
        timeout=10,
    )
    return {"True": True, "False": False}[result.strip()]


def observe(case, fixture):
    before, after, requirement, expected, argument = fixture
    with tempfile.TemporaryDirectory(prefix="frozen-conflict-") as folder:
        repo = Path(folder)
        git(repo, "init", "--quiet")
        git(repo, "config", "user.email", "fixture@example.invalid")
        git(repo, "config", "user.name", "Fixture")
        (repo / "behavior.py").write_text(before)
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "fixture base")
        base = git(repo, "rev-parse", "HEAD")
        (repo / "behavior.py").write_text(after)
        git(repo, "commit", "-qam", "fixture head")
        head = git(repo, "rev-parse", "HEAD")
        snapshot = freeze(repo, base, head, case, requirement)
        corpus = Corpus(snapshot)
        span = corpus.read("behavior.py", 1, len(after.splitlines()))
        prior, current = observed(repo, base, argument), observed(repo, head, argument)
        claim = snapshot["clause_refs"][0]["clause_id"]
        fact = {
            "snapshot": corpus.version,
            "claim_id": claim,
            "status": "supported" if current == expected else "directly_opposed",
            "condition": "top-level FEATURE" if argument is None else "accepts(paid=True)",
            "expected": expected,
            "observed": current,
            "evidence_ids": [claim, span["evidence_id"]],
        }
        outbound = []
        adapter = Adapter("live", outbound=outbound)
        result = route_review(
            snapshot, corpus, {"selected": [span]}, adapter, verified_facts=[fact]
        )
    intended = "resolved" if expected == current else "confirmed_conflict"
    return {
        "case": case,
        "mode": "live",
        "fixture_digest": digest(fixture),
        "snapshot_id": snapshot["snapshot_id"],
        "base_observed": prior,
        "head_observed": current,
        "fact": fact,
        "expected_route": intended,
        "route": result["action"],
        "deep_calls": result["deep_calls"],
        "provider_attempts": adapter.records,
        "outbound_manifest": outbound,
        "verified": intended == result["action"] and result["deep_calls"] == 0,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    results = [observe(case, fixture) for case, fixture in FIXTURES.items()]
    args.output.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps([{key: row[key] for key in ("case", "route", "verified")} for row in results]))


if __name__ == "__main__":
    main()
