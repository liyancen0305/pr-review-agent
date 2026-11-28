from dataclasses import replace

import pytest

from review_agent.evidence import (
    InvalidEvidence,
    attribution,
    match_ci,
    sign_outer_receipt,
    verify_receipt,
)
from review_agent.evidence import (
    TestRequest as Request,
)

KEY = b"development-only-key-not-a-production-secret"


def question():
    return Request(
        "request",
        "run",
        "version",
        "controller",
        "a" * 40,
        "b" * 40,
        "profile",
        "image",
        "fixture",
        "test-patch",
        "code-patch",
        ("test_update.py::test_update",),
        "update",
        {"budget": -3},
        "reject and preserve stored value",
        {"budget": 12},
    )


def receipt(request=None, **overrides):
    request = request or question()
    arguments = {
        "runner_id": "development-runner",
        "exit_class": "pass",
        "collected": list(request.test_ids),
        "skipped": [],
        "observed": {"budget": 12},
        "process_exit": 0,
        "external_run": "development://controlled-receipt",
        "source": "controlled_protocol_sample",
    }
    return sign_outer_receipt(KEY, request, **(arguments | overrides))


def verification():
    return {"key": KEY, "trusted_runner": "development-runner", "allow_development": True}


def test_valid_protocol_sample_does_not_grant_publication():
    result = match_ci(receipt(), question(), **verification())
    assert result["covered"]
    assert not result["automatic_commit_allowed"]
    with pytest.raises(InvalidEvidence, match="development"):
        verify_receipt(receipt(), question(), key=KEY, trusted_runner="development-runner")


@pytest.mark.parametrize(
    "field,value",
    [
        ("tree", "other-tree"),
        ("head", "other-head"),
        ("version_id", "other-version"),
        ("run_id", "other-run"),
        ("request_id", "other-request"),
        ("recipient", "other-recipient"),
        ("entry_point", "create"),
        ("target_input", {"budget": 99}),
        ("target_input", {"budget": 101}),
        ("test_patch_digest", "other-test"),
        ("code_patch_digest", "other-code"),
        ("profile_digest", "other-profile"),
        ("image_digest", "other-image"),
        ("fixture_digest", "other-fixture"),
        ("assertion", "different assertion"),
        ("expected", {"budget": -3}),
    ],
)
def test_ci_question_mismatch_stays_open(field, value):
    result = match_ci(receipt(), replace(question(), **{field: value}), **verification())
    assert not result["covered"]
    assert field in result["reason"]
    assert not result["automatic_commit_allowed"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"collected": []},
        {"skipped": ["test_update.py::test_update"]},
        {"exit_class": "timeout"},
        {"exit_class": "environment_failure"},
        {"exit_class": "test_error"},
        {"exit_class": "not_run"},
        {"observed": {"budget": -3}},
        {"process_exit": 1},
        {"external_run": ""},
    ],
)
def test_missing_or_non_business_evidence_cannot_cover(overrides):
    result = match_ci(receipt(**overrides), question(), **verification())
    assert not result["covered"]
    assert not result["automatic_commit_allowed"]


def test_forged_pass_text_cannot_change_signature():
    sample = receipt()
    sample["record"]["observed"] = {"budget": "PASSED"}
    with pytest.raises(InvalidEvidence, match="signature"):
        verify_receipt(sample, question(), **verification())


def test_business_failure_is_evidence_but_blocks_writes():
    sample = receipt(
        exit_class="business_assertion_failure", observed={"budget": -3}, process_exit=1
    )
    result = match_ci(sample, question(), **verification())
    assert result["covered"] and result["exit_class"] == "business_assertion_failure"
    assert not result["automatic_commit_allowed"]


def test_four_ci_attribution_histories():
    red = {"exit_class": "business_assertion_failure", "observed": -3}
    green = {"exit_class": "pass", "observed": 12}
    assert attribution(red, [red, red]) == "pre_existing"
    assert attribution(green, [red, red]) == "attributable_to_head"
    assert attribution(green, [red, green]) == "unstable"
    assert attribution(None, [red, red]) == "attribution_unknown"


def test_boolean_input_cannot_reuse_integer_receipt():
    integer = replace(question(), target_input={"budget": 1})
    boolean = replace(question(), target_input={"budget": True})
    result = match_ci(receipt(integer), boolean, **verification())
    assert not result["covered"]
    assert "target_input" in result["reason"]


def test_boolean_observation_cannot_establish_integer_assertion():
    target = replace(question(), expected={"budget": 1})
    result = match_ci(receipt(target, observed={"budget": True}), target, **verification())
    assert not result["covered"]


def test_real_local_comparison_and_controls(tmp_path):
    from review_agent.local_evidence import compare_fixture

    results = compare_fixture(tmp_path / "runs")
    assert results["head"]["exit_class"] == "business_assertion_failure"
    assert results["head"]["observed"] == {"budget": -3}
    assert results["candidate"]["exit_class"] == "pass"
    assert results["candidate"]["observed"] == {"budget": 12}
    assert not any(result["publication_eligible"] for result in results.values())


def test_candidate_observation_binds_pr_version_and_payload():
    import hashlib
    import hmac

    from review_agent.common import canonical, digest
    from review_agent.publication import verify_candidate_observation
    from review_agent.state import Denied

    key = b"k" * 32
    snapshot = {"pr": 1, "base": "base", "head": "head", "requirement_digest": "requirements"}
    record = {
        "observation_source": "protected_runner_format_candidate",
        "repository": "liyancen0305/pr-review-agent",
        "pull_request": 1,
        "base": "base",
        "head": "head",
        "requirements_digest": "requirements",
        "candidate_tree": "tree",
        "payload_hash": "payload",
        "checks": ["isolated_ruff_0_9_10", "same_python_ast", "exact_candidate_tree"],
        "control_commit": "controller",
        "run_id": "123",
        "image_id": "sha256:" + "a" * 64,
    }

    def verify(value, **options):
        receipt = {
            "record": value,
            "signature": hmac.new(key, canonical(value), hashlib.sha256).hexdigest(),
        }
        checked = verify_candidate_observation(
            receipt,
            key=key,
            snapshot=snapshot,
            expected_tree="tree",
            payload_hash="payload",
            control_commit="controller",
            run_id="123",
            **options,
        )
        assert checked == digest(receipt)

    verify(record)
    for field in ("pull_request", "head", "candidate_tree", "payload_hash", "run_id"):
        with pytest.raises(Denied, match=field):
            verify(record | {field: "different"})
    application = {"profile": "fixture", "head": {"exit": 0}, "candidate": {"exit": 0}}
    verify(record | {"application_tests": application}, expected_application=application)
    with pytest.raises(Denied, match="application_tests"):
        verify(record, expected_application=application)
