"""Version-bound author delivery. Publication remains a writer responsibility."""

import json
import re
from pathlib import Path

from .common import canonical, digest
from .provider import CANARY

SEVERITY = {"low": 0, "medium": 1, "high": 2}
SAFE_TEST = re.compile(r"[A-Za-z0-9_./:-]+")


def normalize_findings(findings, evidence, *, version):
    unique = {}
    for finding in findings:
        citations = finding["evidence_ids"]
        if not citations or any(
            item not in evidence or evidence[item]["version"] != version for item in citations
        ):
            raise ValueError("finding has foreign or unavailable evidence")
        priority = SEVERITY[finding["impact"]]
        identity = digest([finding["root_cause"], finding["location"], finding["condition"]])
        previous = unique.get(identity)
        if previous is None or priority > SEVERITY[previous["impact"]]:
            unique[identity] = finding | {"finding_id": identity}
    return sorted(unique.values(), key=lambda item: (-SEVERITY[item["impact"]], item["finding_id"]))


def attachments_for_plan(plan, comparison, *, test_patch, code_patch=""):
    if digest(test_patch.encode()) != plan["test_patch_digest"]:
        raise ValueError("delivered test bytes differ from the execution binding")
    test_id = plan["test_id"]
    if not SAFE_TEST.fullmatch(test_id):
        raise ValueError("invalid executable test ID")
    original = comparison["observations"]["head"]
    status = original["exit_class"]
    if status not in {"pass", "business_assertion_failure"}:
        raise ValueError("test lacks a business observation")
    binding = comparison["binding"]
    if any(binding.get(key) != plan[key] for key in ("head_tree", "test_patch_digest", "test_id")):
        raise ValueError("attachment plan does not match verified run")

    def make(kind, data, tree):
        return {
            "kind": kind,
            "digest": digest(data.encode()),
            "tested_tree": tree,
            "patch": data,
            "apply": f"git apply --check {kind}.patch && git apply {kind}.patch",
            "reproduce": f"python -m pytest {test_id}",
        }

    artifacts = [make("tests", test_patch, plan["head_tree"])]
    if comparison["status"] == "verified_candidate":
        if not code_patch or digest(code_patch.encode()) != plan["code_patch_digest"]:
            raise ValueError("delivered source bytes differ from the execution binding")
        if binding.get("code_patch_digest") != plan["code_patch_digest"]:
            raise ValueError("source plan does not match verified run")
        artifacts.append(make("source", code_patch, binding["candidate_tree"]))
    return {
        "status": status,
        "target_input": plan["target_input"],
        "expected": plan["expected"],
        "observed": original["observed"],
        "author_action": "Add the executed test to the PR.",
        "artifacts": artifacts,
        "source_status": comparison["status"],
    }


def plain(value):
    text = str(value).replace("\r", " ").replace("\n", " ")
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("@", "&#64;")
        .replace("[", "&#91;")
        .replace("]", "&#93;")
        .replace("`", "&#96;")
    )


def render_review(result):
    lines = [
        f"Review of `{plain(result['head'][:12])}`",
        f"Reviewed scope: {plain(', '.join(result['reviewed_scope']) or 'none recorded')}",
    ]
    if result["unreviewed_scope"]:
        lines.append(f"Unreviewed scope: {plain(', '.join(result['unreviewed_scope']))}")
    for finding in result["findings"][:3]:
        lines.append(
            f"- **{plain(finding['impact'])}** at {plain(finding['location'])}. "
            f"{plain(finding['summary'])} {plain(finding['author_action'])}"
        )
    if len(result["findings"]) > 3:
        lines.append(
            f"{len(result['findings']) - 3} additional findings are in the version result."
        )
    for delivery in result["test_deliveries"]:
        lines.append(delivery["author_action"])
        lines.append(
            f"Input `{plain(delivery['target_input'])}`. Expected "
            f"`{plain(delivery['expected'])}`, observed `{plain(delivery['observed'])}`."
        )
        if delivery["status"] == "business_assertion_failure":
            lines.append(
                plain(delivery.get("logic_recommendation", "Inspect the failing assertion."))
            )
        if delivery["source_status"] == "partial":
            lines.append("The candidate source change remains unverified.")
        for artifact in delivery["artifacts"]:
            lines.append(f"{artifact['kind'].capitalize()} patch digest: `{artifact['digest']}`.")
            lines.append(f"Reproduce with `{artifact['reproduce']}`.")
            patch = artifact["patch"]
            if len(patch.encode()) <= 4096:
                fence = "`" * max(3, 1 + max(map(len, re.findall(r"`+", patch)), default=0))
                lines.append(f"{fence}diff\n{patch}{fence}")
    return "\n\n".join(lines) + "\n"


def prepare_result(
    *,
    version,
    head,
    requirement_digest,
    findings,
    evidence,
    reviewed_scope,
    unreviewed_scope,
    deliveries,
    stop_reason,
    cost,
):
    findings = normalize_findings(findings, evidence, version=version)
    artifacts = [artifact for delivery in deliveries for artifact in delivery["artifacts"]]
    render_data = {
        "version": version,
        "head": head,
        "requirement_digest": requirement_digest,
        "risk": findings[0]["impact"] if findings else "low",
        "impact_unresolved": bool(unreviewed_scope),
        "reviewed_scope": reviewed_scope,
        "unreviewed_scope": unreviewed_scope,
        "findings": findings,
        "test_deliveries": deliveries,
        "stop_reason": stop_reason,
        "cost": cost,
        "side_effects": [],
    }
    comment = render_review(render_data)
    payload = {
        "version": version,
        "head": head,
        "requirement_digest": requirement_digest,
        "comment_digest": digest(comment.encode()),
        "artifact_digests": [entry["digest"] for entry in artifacts],
    }
    return render_data | {
        "comment": comment,
        "artifacts": artifacts,
        "payload_hash": digest(payload),
    }


def replay_delivery(result, *, current_version, current_head, requirement_digest):
    context = (result["version"], result["head"], result["requirement_digest"])
    if context != (current_version, current_head, requirement_digest):
        return {"action": "archive", "version": result["version"]}
    if render_review(result) != result["comment"]:
        raise ValueError("rendered comment does not match validated result")
    artifacts = [
        artifact for delivery in result["test_deliveries"] for artifact in delivery["artifacts"]
    ]
    if artifacts != result["artifacts"] or any(
        digest(artifact["patch"].encode()) != artifact["digest"] for artifact in artifacts
    ):
        raise ValueError("rendered attachment does not match validated bytes")
    expected = digest(
        {
            "version": current_version,
            "head": current_head,
            "requirement_digest": requirement_digest,
            "comment_digest": digest(result["comment"].encode()),
            "artifact_digests": [artifact["digest"] for artifact in artifacts],
        }
    )
    if expected != result["payload_hash"]:
        raise ValueError("delivery replay hash mismatch")
    if CANARY.search(result["comment"]) or any(CANARY.search(item["patch"]) for item in artifacts):
        raise ValueError("delivery blocked by outbound marker policy")
    return {"action": "validated_draft", "payload_hash": expected}


def save_private_archive(result, root):
    """Persist immutable local evidence for the original version."""
    directory = Path(root) / digest(result["version"]) / result["payload_hash"]
    directory.mkdir(parents=True, exist_ok=False, mode=0o700)
    for artifact in {item["digest"]: item for item in result["artifacts"]}.values():
        target = directory / (artifact["digest"] + ".patch")
        with target.open("xb") as stream:
            stream.write(artifact["patch"].encode())
    with (directory / "review.json").open("xb") as stream:
        stream.write(canonical(result) + b"\n")
    return directory


def read_private_artifact(directory, checksum):
    if not re.fullmatch("[a-f0-9]{64}", checksum):
        raise ValueError("invalid attachment digest")
    directory = Path(directory)
    metadata = json.loads((directory / "review.json").read_bytes())
    if checksum not in {item["digest"] for item in metadata["artifacts"]}:
        raise ValueError("attachment not registered for this version")
    data = (directory / (checksum + ".patch")).read_bytes()
    if digest(data) != checksum:
        raise ValueError("stored attachment changed")
    return data
