import subprocess

import pytest

from review_agent.light_review import boolean_commitment_facts, route_review
from review_agent.provider import Adapter
from review_agent.retrieval import Corpus
from review_agent.snapshot import freeze


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


@pytest.fixture
def review_fixture(tmp_path):
    git(tmp_path, "init", "-b", "main", "--quiet")
    git(tmp_path, "config", "user.email", "fixture@example.invalid")
    git(tmp_path, "config", "user.name", "Fixture")
    path = tmp_path / "settings.py"
    path.write_text("FEATURE = False\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    base = git(tmp_path, "rev-parse", "HEAD")
    path.write_text("FEATURE = True\n")
    git(tmp_path, "commit", "-qam", "head")
    head = git(tmp_path, "rev-parse", "HEAD")
    snapshot = freeze(
        tmp_path, base, head, "Disable feature", "Disable FEATURE.\nRetain export date."
    )
    corpus = Corpus(snapshot)
    retrieval = {"selected": [corpus.read("settings.py", 1, 1)]}
    facts = boolean_commitment_facts(snapshot, corpus, retrieval, tmp_path)
    return snapshot, corpus, retrieval, facts


def proposal(fact, **alterations):
    return {
        "action": "confirmed_conflict",
        "claim_id": fact["claim_id"],
        "condition": fact["condition"],
        "expected": fact["expected"],
        "observed": fact["observed"],
        "evidence_ids": fact["evidence_ids"],
        "covered": [],
        "open_questions": ["What happens to export date?"],
        "question": "Does the export retain its date?",
        "next_read": None,
    } | alterations


def test_t05_proven_opposite_stops_with_two_citations(review_fixture):
    snapshot, corpus, retrieval, facts = review_fixture
    assert len(facts) == 1
    adapter = Adapter("dev")
    result = route_review(
        snapshot,
        corpus,
        retrieval,
        adapter,
        verified_facts=facts,
        development_proposal=proposal(facts[0]),
    )
    assert result["action"] == "confirmed_conflict"
    assert result["deep_calls"] == 0
    assert len(result["finding"]["evidence_ids"]) == 2
    assert any(claim["status"] == "unreviewed" for claim in result["claims"].values())


def test_t37_unproven_claim_and_omission_stay_open(review_fixture):
    snapshot, corpus, retrieval, facts = review_fixture
    adapter = Adapter("dev")
    result = route_review(
        snapshot, corpus, retrieval, adapter, development_proposal=proposal(facts[0])
    )
    assert result["action"] == "investigate"
    assert len(result["outstanding_claims"]) == 2
    assert result["open_questions"] == ["What happens to export date?"]


def test_t24_invalid_citations_get_one_correction(review_fixture):
    snapshot, corpus, retrieval, facts = review_fixture
    adapter = Adapter("dev")
    result = route_review(
        snapshot,
        corpus,
        retrieval,
        adapter,
        development_proposal=proposal(facts[0], evidence_ids=["foreign-evidence"]),
    )
    assert result["action"] == "investigate"
    assert result["proposal"] is None
    assert [attempt["status"] for attempt in result["provider_attempts"]] == ["invalid", "invalid"]


def test_format_route_is_model_free(review_fixture):
    snapshot, corpus, retrieval, _ = review_fixture
    adapter = Adapter("dev")
    assert (
        route_review(snapshot, corpus, retrieval, adapter, format_verified=True)["action"]
        == "format"
    )
    assert not adapter.records


def test_fully_scoped_independent_conflict_survives_unavailable_proposal(review_fixture, tmp_path):
    original, _, _, _ = review_fixture
    snapshot = freeze(tmp_path, original["base"], original["head"], "Disable", "Disable FEATURE.")
    corpus = Corpus(snapshot)
    retrieval = {"selected": [corpus.read("settings.py", 1, 1)]}
    facts = boolean_commitment_facts(snapshot, corpus, retrieval, tmp_path)
    adapter = Adapter("dev", scenario="malformed")
    result = route_review(snapshot, corpus, retrieval, adapter, verified_facts=facts)
    assert result["action"] == "confirmed_conflict"
    assert result["decision_source"] == "independent_boolean_evidence"
    assert result["proposal"] is None and result["deep_calls"] == 0
    assert len(result["finding"]["evidence_ids"]) == 2
