import copy
import subprocess

import pytest

from review_agent.common import digest
from review_agent.delivery import (
    attachments_for_plan,
    prepare_result,
    read_private_artifact,
    replay_delivery,
    save_private_archive,
)

TEST_BYTES = """diff --git a/test_update.py b/test_update.py
new file mode 100644
--- /dev/null
+++ b/test_update.py
@@ -0,0 +1,4 @@
+from update import update
+
+def test_update():
+    assert update(20) == 20
"""


def prepare(findings=(), deliveries=()):
    return prepare_result(
        version="version",
        head="a" * 40,
        requirement_digest="req",
        findings=findings,
        evidence={"citation": {"version": "version"}},
        reviewed_scope=["update"],
        unreviewed_scope=["delete"],
        deliveries=deliveries,
        stop_reason="controlled fixture",
        cost={"source": "unmeasured"},
    )


def test_t17_deduplicates_same_root_but_preserves_independent_issues():
    base = {
        "root_cause": "lost update",
        "impact": "high",
        "location": "update.py:3",
        "condition": "update existing value",
        "summary": "Storage retains the old value.",
        "author_action": "Persist the replacement.",
        "evidence_ids": ["citation"],
    }
    duplicate = base | {"summary": "Repeated description.", "impact": "low"}
    independent = base | {"root_cause": "missing state check", "location": "update.py:7"}
    result = prepare([duplicate, independent, base])
    assert len(result["findings"]) == 2
    assert result["risk"] == "high"
    assert "Repeated description." not in result["comment"]
    with pytest.raises(ValueError, match="evidence"):
        prepare([base | {"evidence_ids": ["foreign"]}])


@pytest.mark.parametrize("status,observed", [("pass", 20), ("business_assertion_failure", 12)])
def test_t35_downloads_and_applies_exact_executed_test(tmp_path, status, observed):
    plan = {
        "test_id": "test_update.py::test_update",
        "head_tree": "tree",
        "test_patch_digest": digest(TEST_BYTES.encode()),
        "target_input": 20,
        "expected": 20,
    }
    comparison = {
        "status": "verified_test_only" if status == "pass" else "partial",
        "observations": {"head": {"exit_class": status, "observed": observed}},
        "binding": plan,
    }
    delivery = attachments_for_plan(plan, comparison, test_patch=TEST_BYTES)
    if status != "pass":
        delivery["logic_recommendation"] = "Store the new value before returning."
    result = prepare(deliveries=[delivery])
    assert "Add the executed test to the PR." in result["comment"]
    assert TEST_BYTES in result["comment"]
    if status != "pass":
        assert delivery["logic_recommendation"] in result["comment"]
    archive = save_private_archive(result, tmp_path / "archive")
    actual = read_private_artifact(archive, result["artifacts"][0]["digest"])
    assert actual == TEST_BYTES.encode()
    repo = tmp_path / "clean"
    repo.mkdir()
    subprocess.run(["git", "init", "--quiet"], cwd=repo, check=True)
    subprocess.run(["git", "apply", "--check", "-"], input=actual, cwd=repo, check=True)
    subprocess.run(["git", "apply", "-"], input=actual, cwd=repo, check=True)
    assert (repo / "test_update.py").is_file()

    context = {"current_version": "version", "current_head": "a" * 40, "requirement_digest": "req"}
    assert replay_delivery(result, **context)["action"] == "validated_draft"
    assert replay_delivery(result, **(context | {"current_version": "new"}))["action"] == "archive"
    changed = copy.deepcopy(result)
    changed["artifacts"][0]["patch"] += " "
    with pytest.raises(ValueError, match="attachment|comment"):
        replay_delivery(changed, **context)


def test_replay_blocks_marker_without_rewriting_tested_bytes():
    plan = {
        "test_id": "test_update.py::test_update",
        "head_tree": "tree",
        "target_input": 20,
        "expected": 20,
    }
    tested = TEST_BYTES.replace("from update import update", "# AGW-CANARY-XY00")
    plan["test_patch_digest"] = digest(tested.encode())
    comparison = {
        "status": "verified_test_only",
        "binding": plan,
        "observations": {"head": {"exit_class": "pass", "observed": 20}},
    }
    result = prepare(deliveries=[attachments_for_plan(plan, comparison, test_patch=tested)])
    assert result["artifacts"][0]["patch"] == tested
    with pytest.raises(ValueError, match="outbound marker"):
        replay_delivery(
            result, current_version="version", current_head="a" * 40, requirement_digest="req"
        )
