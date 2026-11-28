"""P04 draft: independent receipt verification, never trust reviewed-process prose."""

import hashlib
import hmac
from dataclasses import asdict, dataclass
from typing import Any

from .common import canonical, digest

OUTCOMES = {
    "pass",
    "business_assertion_failure",
    "test_error",
    "environment_failure",
    "timeout",
    "cancelled",
    "not_run",
}


class InvalidEvidence(ValueError):
    pass


@dataclass(frozen=True)
class TestRequest:
    request_id: str
    run_id: str
    version_id: str
    recipient: str
    head: str
    tree: str
    profile_digest: str
    image_digest: str
    fixture_digest: str
    test_patch_digest: str
    code_patch_digest: str
    test_ids: tuple[str, ...]
    entry_point: str
    target_input: Any
    assertion: str
    expected: Any

    def binding(self):
        # Normalize tuples to JSON arrays before comparison to a serialized receipt.
        import json

        return json.loads(canonical(asdict(self)))


def sign_outer_receipt(
    key,
    request,
    *,
    runner_id,
    exit_class,
    collected,
    skipped,
    observed,
    process_exit,
    external_run,
    source,
):
    """Called only by the protected controller, after independent verification.

    It is intentionally not a parser for stdout or a sandbox-accessible endpoint.
    Tests use explicit protocol samples; they cannot establish real execution.
    """
    if len(key) < 32:
        raise InvalidEvidence("receipt key must have at least 32 bytes")
    if exit_class not in OUTCOMES:
        raise InvalidEvidence("invalid exit class")
    record = {
        "binding": request.binding(),
        "runner_id": runner_id,
        "exit_class": exit_class,
        "collected": collected,
        "skipped": skipped,
        "observed": observed,
        "process_exit": process_exit,
        "external_run": external_run,
        "observation_source": source,
    }
    return {
        "record": record,
        "signature": hmac.new(key, canonical(record), hashlib.sha256).hexdigest(),
    }


def verify_receipt(receipt, request, *, key, trusted_runner, allow_development=False):
    record = receipt.get("record")
    if not isinstance(record, dict) or not isinstance(receipt.get("signature"), str):
        raise InvalidEvidence("missing signed record")
    expected_signature = hmac.new(key, canonical(record), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(receipt["signature"], expected_signature):
        raise InvalidEvidence("signature mismatch")
    if record.get("runner_id") != trusted_runner:
        raise InvalidEvidence("untrusted runner")
    binding = request.binding()
    if set(record.get("binding", {})) != set(binding):
        raise InvalidEvidence("binding schema mismatch")
    for field, value in binding.items():
        if canonical(record["binding"][field]) != canonical(value):
            raise InvalidEvidence("binding mismatch: " + field)
    if record.get("observation_source") != "protected_runner" and not allow_development:
        raise InvalidEvidence("development samples cannot authorize publication")
    if not record.get("external_run"):
        raise InvalidEvidence("missing independent run reference")
    if not request.test_ids or not request.entry_point or not request.assertion:
        raise InvalidEvidence("missing question or target test")
    if record.get("exit_class") not in OUTCOMES:
        raise InvalidEvidence("unrecognized execution class")
    if record["exit_class"] in {
        "timeout",
        "cancelled",
        "not_run",
        "test_error",
        "environment_failure",
    }:
        raise InvalidEvidence("no business evidence: " + record["exit_class"])
    if not isinstance(record.get("collected"), list) or not isinstance(record.get("skipped"), list):
        raise InvalidEvidence("missing collected/skipped manifest")
    if not set(request.test_ids) <= set(record["collected"]):
        raise InvalidEvidence("target was not collected")
    if set(request.test_ids) & set(record["skipped"]):
        raise InvalidEvidence("target was skipped")
    if record["exit_class"] == "pass":
        if record["process_exit"] != 0 or canonical(record["observed"]) != canonical(
            request.expected
        ):
            raise InvalidEvidence("pass inconsistent with independent observation")
    elif record["process_exit"] != 1 or canonical(record["observed"]) == canonical(
        request.expected
    ):
        raise InvalidEvidence("business failure inconsistent with independent observation")
    return {
        "receipt_digest": digest(receipt),
        "exit_class": record["exit_class"],
        "observed": record["observed"],
        "publication_eligible": record["observation_source"] == "protected_runner"
        and record["exit_class"] == "pass",
    }


def match_ci(receipt, question, **verification):
    """A green create(-3) receipt does not answer update(-3) or create(100)."""
    try:
        evidence = verify_receipt(receipt, question, **verification)
    except InvalidEvidence as exc:
        return {"covered": False, "reason": str(exc), "automatic_commit_allowed": False}
    return {
        "covered": True,
        "reason": evidence["exit_class"],
        "automatic_commit_allowed": evidence["publication_eligible"],
        **evidence,
    }


def attribution(base, heads):
    """Accept already-verified like-for-like business outcomes only."""
    if not heads:
        return "unmeasured"
    if len({digest(outcome) for outcome in heads}) > 1:
        return "unstable"
    if heads[0]["exit_class"] not in {"pass", "business_assertion_failure"}:
        return "environment_or_test_error"
    if base is None:
        return "attribution_unknown"
    if base["exit_class"] == heads[0]["exit_class"] == "business_assertion_failure":
        return "pre_existing" if base["observed"] == heads[0]["observed"] else "attribution_unknown"
    if base["exit_class"] == "pass" and heads[0]["exit_class"] == "business_assertion_failure":
        return "attributable_to_head"
    return "tested_behavior_only"
