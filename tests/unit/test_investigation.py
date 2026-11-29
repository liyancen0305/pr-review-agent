from dataclasses import replace
from types import SimpleNamespace

import pytest

from review_agent.common import digest
from review_agent.evidence import InvalidEvidence, sign_outer_receipt
from review_agent.evidence import TestRequest as Request
from review_agent.investigation import investigate, patch_binding, verify_patch_cycle
from review_agent.provider import Adapter

TEST = """diff --git a/test_update.py b/test_update.py
new file mode 100644
--- /dev/null
+++ b/test_update.py
@@ -0,0 +1 @@
+def test_update(): assert True
"""
CODE = """diff --git a/update.py b/update.py
--- a/update.py
+++ b/update.py
@@ -1 +1 @@
-value = -3
+value = 12
"""
KEY = b"x" * 32


def test_t43_same_test_and_candidate_tree_are_required():
    corpus = SimpleNamespace(
        version="snapshot", head="head", tree="original", sources={"update.py"}
    )
    plan = patch_binding(
        {
            "test_patch": TEST,
            "code_patch": CODE,
            "test_id": "test_update.py::test_update",
            "target_input": -3,
            "expected": 12,
        },
        corpus,
    )
    base = Request(
        "head-request",
        "run",
        "version",
        "writer",
        "head",
        "original",
        "profile",
        "image",
        "fixture",
        plan["test_patch_digest"],
        digest(b""),
        (plan["test_id"],),
        "update",
        -3,
        "persisted value",
        12,
    )
    candidate = replace(
        base, request_id="candidate", tree="revised", code_patch_digest=digest(CODE.encode())
    )
    regressions = replace(
        candidate, request_id="regressions", test_ids=("test_create.py::test_create",)
    )

    def execution(request, observed):
        passed = observed == request.expected
        return request, sign_outer_receipt(
            KEY,
            request,
            runner_id="fixture",
            exit_class="pass" if passed else "business_assertion_failure",
            collected=list(request.test_ids),
            skipped=[],
            observed=observed,
            process_exit=0 if passed else 1,
            external_run="fixture://protocol",
            source="controlled_protocol_sample",
        )

    verification = {"key": KEY, "trusted_runner": "fixture", "allow_development": True}
    original = execution(base, -3)
    checks = [execution(regressions, 12)]
    assert (
        verify_patch_cycle(plan, execution(base, 12), verification=verification)["status"]
        == "verified_test_only"
    )
    assert (
        verify_patch_cycle(
            plan,
            original,
            candidate=execution(candidate, -3),
            verification=verification,
        )["status"]
        == "partial"
    )
    assert (
        verify_patch_cycle(
            plan,
            original,
            candidate=execution(candidate, 12),
            regressions=checks,
            verification=verification,
        )["status"]
        == "verified_candidate"
    )
    with pytest.raises(InvalidEvidence, match="binding"):
        verify_patch_cycle(
            plan,
            original,
            candidate=execution(replace(candidate, test_patch_digest="other"), 12),
            regressions=checks,
            verification=verification,
        )


def test_t07_proposal_waits_for_independent_validation():
    corpus = SimpleNamespace(
        version="snapshot", head="head", tree="original", sources={"update.py"}
    )
    light = {
        "snapshot": "snapshot",
        "action": "investigate",
        "evidence": {},
        "claims": {"claim": {"status": "unreviewed"}},
        "question": "Does update persist?",
    }
    proposal = {
        "action": "propose_patch",
        "version": "snapshot",
        "claim_id": "claim",
        "evidence_ids": ["claim"],
        "question": "Does update persist?",
        "unread_dependencies": [],
        "test_id": "test_update.py::test_update",
        "target_input": -3,
        "expected": 12,
        "test_patch": TEST,
        "code_patch": CODE,
    }
    result = investigate(corpus, light, Adapter("dev"), development_proposals=[proposal])
    assert result["status"] == "awaiting_verification"
    assert result["plan"]["test_patch_digest"] == digest(TEST.encode())
    test_only = proposal | {"action": "run_test"}
    del test_only["code_patch"]
    result = investigate(corpus, light, Adapter("dev"), development_proposals=[test_only])
    assert result["status"] == "awaiting_verification"
    assert result["plan"]["test_patch_digest"] == digest(TEST.encode())
    assert result["plan"]["code_patch_digest"] == digest(b"")
    with pytest.raises(ValueError, match="test ID"):
        patch_binding(proposal | {"test_id": "test_create.py::test_create"}, corpus)
    with pytest.raises(ValueError, match="regular"):
        patch_binding(proposal | {"test_patch": TEST.replace("100644", "120000")}, corpus)


def test_t43_real_local_test_detects_update_that_returns_success_without_saving(tmp_path):
    import json
    import sys

    from review_agent.common import tree_digest
    from review_agent.local_evidence import execute

    test_source = """import json
from pathlib import Path
from update import update

def test_update():
    storage = Path("persisted.json")
    storage.write_text(json.dumps({"budget": 12}))
    assert update(storage, 20) == 200
    assert json.loads(storage.read_text()) == {"budget": 20}
"""
    regression_source = """import json
from pathlib import Path

def test_storage_roundtrip():
    path = Path("regression.json")
    path.write_text(json.dumps({"budget": 12}))
    assert json.loads(path.read_text()) == {"budget": 12}
"""
    updated_source = (
        "import json\ndef update(path, budget):\n"
        '    path.write_text(json.dumps({"budget": budget}))\n    return 200\n'
    )
    fixtures = {}
    for variant, source in (
        ("head", "def update(path, budget):\n    return 200\n"),
        ("candidate", updated_source),
    ):
        root = tmp_path / variant
        snapshot = root / "snapshot"
        snapshot.mkdir(parents=True)
        work = root / "work"
        work.mkdir()
        (snapshot / "update.py").write_text(source)
        (snapshot / "pytest.ini").write_text("[pytest]\n")
        (snapshot / "test_update.py").write_text(test_source)
        (snapshot / "test_regression.py").write_text(regression_source)
        fixtures[variant] = (snapshot, work)

    head, _ = fixtures["head"]
    plan = {
        "head": "fixture-head",
        "head_tree": tree_digest(head),
        "test_patch_digest": digest(test_source.encode()),
        "code_patch_digest": digest(updated_source.encode()),
        "test_id": "test_update.py::test_update",
        "target_input": 20,
        "expected": {"budget": 20},
    }

    def run(variant, test_id):
        snapshot, work = fixtures[variant]
        code_digest = digest(b"") if variant == "head" else plan["code_patch_digest"]
        exit_code = execute(work, snapshot, test_id)
        test_is_regression = test_id != plan["test_id"]
        expected = {"budget": 12} if test_is_regression else plan["expected"]
        persisted = "regression.json" if test_is_regression else "persisted.json"
        observed = json.loads((work / persisted).read_text())
        assert exit_code in (0, 1), sys.executable
        request = Request(
            variant + test_id,
            "fixture-run",
            "fixture-version",
            "local",
            plan["head"],
            tree_digest(snapshot),
            "local",
            "local",
            "fixture",
            plan["test_patch_digest"],
            code_digest,
            (test_id,),
            "update",
            20,
            "fresh persisted read",
            expected,
        )
        receipt = sign_outer_receipt(
            KEY,
            request,
            runner_id="local",
            exit_class="pass" if exit_code == 0 else "business_assertion_failure",
            collected=[test_id],
            skipped=[],
            observed=observed,
            process_exit=exit_code,
            external_run=(snapshot.parent / f"{test_id.replace('::', '-')}.log").as_uri(),
            source="real_local_subprocess",
        )
        return request, receipt

    original = run("head", plan["test_id"])
    fixed = run("candidate", plan["test_id"])
    regression = run("candidate", "test_regression.py::test_storage_roundtrip")
    result = verify_patch_cycle(
        plan,
        original,
        candidate=fixed,
        regressions=[regression],
        verification={"key": KEY, "trusted_runner": "local", "allow_development": True},
    )
    assert result["status"] == "verified_candidate"
    assert result["observations"]["head"]["observed"] == {"budget": 12}
    assert result["observations"]["candidate"]["observed"] == {"budget": 20}
    assert not result["observations"]["candidate"]["publication_eligible"]
