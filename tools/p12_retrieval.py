"""Measure the frozen retrieval threshold on live development and holdout queries."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from review_agent.common import digest
from review_agent.provider import Adapter
from review_agent.retrieval import INDEX_REV, THRESHOLD, Corpus, passage_metrics, retrieve
from review_agent.snapshot import freeze

DATASETS = {
    "development": (
        {
            "schedule.py": "def advance(deadline, delta):\n    return deadline + delta\n",
            "test_schedule.py": (
                "from schedule import advance\n"
                "def test_rollover():\n    assert advance(30, 1) == 31\n"
            ),
            "logging.py": "def advance(message):\n    return message.strip()\n",
            "storage.py": "def store(deadline):\n    return {'deadline': deadline}\n",
        },
        (
            ("Where does the end-of-month schedule rollover get checked?", "test_schedule.py"),
            ("Which function adds a duration to a deadline?", "schedule.py"),
        ),
    ),
    "holdout": (
        {
            "normalize.py": "def clean(label):\n    return label.strip().lower()\n",
            "test_normalize.py": (
                "from normalize import clean\n"
                "def test_whitespace():\n    assert clean(' Alpha ') == 'alpha'\n"
            ),
            "storage.py": "def store(label):\n    return {'label': label}\n",
            "messages.py": "def clean(message):\n    return message.replace('!', '')\n",
        },
        (
            ("Where do we exercise surrounding whitespace in a label?", "test_normalize.py"),
            ("Which implementation strips a label and converts it to lowercase?", "normalize.py"),
        ),
    ),
}


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


def observe(name, data, adapter):
    files, queries = data
    with tempfile.TemporaryDirectory(prefix=f"p12-retrieval-{name}-") as directory:
        repo = Path(directory)
        git(repo, "init", "--quiet")
        git(repo, "config", "user.email", "fixture@example.invalid")
        git(repo, "config", "user.name", "Retrieval Fixture")
        for filename, content in files.items():
            (repo / filename).write_text(content)
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "frozen retrieval fixture")
        commit = git(repo, "rev-parse", "HEAD")
        corpus = Corpus(freeze(repo, commit, commit, "Retrieval fixture", ""))
        rows = []
        for question, target in queries:
            relevant = [span["evidence_id"] for span in corpus.spans if span["path"] == target]
            if len(relevant) != 1:
                raise ValueError("fixture no longer identifies one exact relevant span")
            selection = retrieve(
                corpus, question, lambda texts: adapter.call("embed", {"text": texts})
            )
            if selection["paths"]["semantic"]["error"]:
                raise ValueError("live embedding unavailable")
            rows.append(
                {
                    "query_digest": digest(question.encode()),
                    "relevant_evidence_ids": relevant,
                    "selected_evidence_ids": [row["evidence_id"] for row in selection["selected"]],
                    "keyword_baseline": selection["keyword_baseline"],
                    "paths": selection["paths"],
                    "metrics": passage_metrics(selection, relevant),
                }
            )
    return {"fixture_digest": digest(files), "queries": rows}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    outbound = []
    adapter = Adapter("live", outbound=outbound)
    report = {"index_revision": INDEX_REV, "threshold": THRESHOLD, "mode": "live"}
    for name, data in DATASETS.items():
        report[name] = observe(name, data, adapter)
    report["provider_attempts"] = adapter.records
    report["outbound_manifest"] = outbound
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Live retrieval measured at threshold {THRESHOLD}: {args.output}")


if __name__ == "__main__":
    main()
