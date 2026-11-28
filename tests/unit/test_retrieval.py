import json
import subprocess
import threading
from pathlib import Path

import pytest

from review_agent.provider import Adapter
from review_agent.retrieval import (
    Corpus,
    UnavailableEvidence,
    passage_metrics,
    retrieve,
    retrieve_with_gateway,
)
from review_agent.snapshot import freeze
from review_agent.state import State


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


@pytest.fixture
def evidence_repo(tmp_path):
    repo = tmp_path / "fixture"
    repo.mkdir()
    git(repo, "init", "-b", "main", "--quiet")
    git(repo, "config", "user.email", "fixture@example.invalid")
    git(repo, "config", "user.name", "Fixture")
    for path, text in {
        "billing.py": "def save(value):\n    return value\n",
        "test_contract.py": (
            "from billing import save\n\ndef test_contract():\n    assert save(4) == 4\n"
        ),
        "another_save.py": "def save(value):\n    return str(value)\n",
        "invoice.py": "from billing import save\n\ndef invoice():\n    return save(12)\n",
        "docs/product.md": "Store invoice totals.",
        "docs/implementation-prompts.md": "DENIED-CALIBRATION-MARKER",
    }.items():
        target = repo / path
        target.parent.mkdir(exist_ok=True)
        target.write_text(text)
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD")
    (repo / "billing.py").write_text("def save(value):\n    return max(0, value)\n" + "\n" * 85)
    git(repo, "commit", "-qam", "head")
    head = git(repo, "rev-parse", "HEAD")
    return freeze(repo, base, head, "fixture", "", linked=["docs/product.md"])


def vector(x, y):
    return [x, y] + [0.0] * 1022


def test_t38_semantic_only_hit_and_permission_filter(evidence_repo, monkeypatch, tmp_path):
    from review_agent import retrieval

    corpus = Corpus(evidence_repo)
    baseline = retrieval.keyword_search
    semantic_entered = threading.Event()
    keyword_entered = threading.Event()
    reverse_order = False

    def keyword(question, spans):
        keyword_entered.set()
        assert semantic_entered.wait(3)
        if reverse_order:
            threading.Event().wait(0.075)
        return baseline(question, spans)

    def embed(texts):
        semantic_entered.set()
        assert keyword_entered.wait(3)
        assert all("DENIED-CALIBRATION-MARKER" not in text for text in texts)
        assert all("docs/product.md" not in text for text in texts)
        if not reverse_order:
            threading.Event().wait(0.075)
        return {
            "data": [vector(1, 0)]
            + [
                vector(1, 0) if text.startswith("test_contract.py\n") else vector(0, 1)
                for text in texts[1:]
            ]
        }

    monkeypatch.setattr(retrieval, "keyword_search", keyword)
    first = retrieve(corpus, "save invoice", embed)
    reverse_order = True
    second = retrieve(corpus, "save invoice", embed)
    selected = next(span for span in second["selected"] if span["path"] == "test_contract.py")
    assert selected["semantic_rank"] == 1
    assert first["completion"] != second["completion"]
    assert first["selected"] == second["selected"]
    relevant = [selected["evidence_id"]]
    comparison = passage_metrics(first, relevant)
    assert comparison["keyword_recall_at_2"] == 0
    assert comparison["fused_recall_at_2"] == 1
    out = Path(".local/p07-retrieval")
    out.mkdir(parents=True, exist_ok=True)
    report = {
        "source": "controlled_vectors",
        "dataset_digest": corpus.version,
        "metrics": comparison,
        "selection": first,
    }
    (out / f"{tmp_path.name}-{corpus.version}.json").write_text(json.dumps(report, indent=2) + "\n")


def test_t38_gaps_focus_and_exact_reads(evidence_repo):
    corpus = Corpus(evidence_repo, linked_requirements=["docs/product.md"])

    def unavailable(_):
        raise TimeoutError

    result = retrieve(corpus, "totally unrelated", unavailable, symbol="invoice")
    assert result["selected"] == []
    assert result["focused"]["path"] == "invoice.py"
    assert not result["symbol_unresolved"]
    assert "search_unavailable:semantic" in result["gaps"]
    assert corpus.read("billing.py", 1, 85)["clipped"]
    assert corpus.read_diff("billing.py", 1, 2)["path"] == "billing.py"
    assert corpus.read_linked_requirement("docs/product.md", 1, 1)["source"] == "requirement"
    for path in ("../invoice.py", "docs/implementation-prompts.md"):
        with pytest.raises(UnavailableEvidence):
            corpus.read(path, 1, 1)
    with pytest.raises(UnavailableEvidence):
        corpus.read_diff("invoice.py", 1, 2)
    no_hits = retrieve(
        corpus,
        "totally unrelated",
        lambda texts: {"data": [vector(1, 0)] + [vector(0, 1)] * (len(texts) - 1)},
    )
    assert no_hits["selected"] == []
    assert not any(path["error"] for path in no_hits["paths"].values())


def test_gateway_records_embedding_against_frozen_version(evidence_repo, tmp_path):
    corpus = Corpus(evidence_repo)
    state = State(tmp_path / "gateway.sqlite")
    state.enqueue("fixture/1", "fixture", corpus.version)
    lease = state.claim("fixture/1", "retrieval")
    result = retrieve_with_gateway(state, lease, corpus, "invoice", Adapter("dev"))
    assert result["paths"]["semantic"]["provider_attempts"][0]["status"] == "success"
    row = state.db.execute("SELECT tool,status,version_id FROM requests").fetchone()
    assert tuple(row) == ("embed", "success", lease["version_id"])


def test_t38_separate_controlled_holdout(tmp_path):
    repo = tmp_path / "holdout"
    repo.mkdir()
    git(repo, "init", "-b", "main", "--quiet")
    git(repo, "config", "user.email", "fixture@example.invalid")
    git(repo, "config", "user.name", "Fixture")
    (repo / "orders.py").write_text("def persist(order):\n    return order\n")
    (repo / "shipping.py").write_text("def shipping(weight):\n    return weight\n")
    (repo / "test_roundtrip.py").write_text(
        "from orders import persist\n\ndef test_roundtrip():\n    assert persist(7) == 7\n"
    )
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "holdout")
    head = git(repo, "rev-parse", "HEAD")
    corpus = Corpus(freeze(repo, head, head, "", ""))
    basis = {"test_roundtrip.py": vector(0.8, 0.6), "shipping.py": vector(0.6, 0.8)}

    def embed(texts):
        return {
            "data": [vector(1, 0)]
            + [basis.get(text.splitlines()[0], vector(0, 1)) for text in texts[1:]]
        }

    result = retrieve(corpus, "durability", embed)
    assert [span["path"] for span in result["selected"]] == ["test_roundtrip.py"]
    assert result["selected"][0]["keyword_rank"] is None
    assert result["threshold"] == 0.70
