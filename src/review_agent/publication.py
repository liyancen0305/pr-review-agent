"""Replay evidence for a narrowly scoped mechanical publication."""

import json

from .common import digest
from .evidence import InvalidEvidence, verify_receipt
from .formatting import validate_candidate
from .state import Denied, State


def replay_format(
    state,
    lease,
    snapshot,
    repo,
    ruff,
    proposed,
    request,
    receipt,
    *,
    key,
    trusted_runner,
    issue=False,
):
    """Validate an exact delta and its completed sandbox request in the audit chain."""
    payload_hash = validate_candidate(snapshot, repo, ruff, proposed)
    with state.transaction():
        current = state.fenced(lease)
        version_id, run_id = current["version_id"], current["run_id"]
        if (
            current["state"] != "VALIDATE"
            or current["snapshot_id"] != snapshot["snapshot_id"]
            or (request.version_id, request.run_id) != (version_id, run_id)
            or request.head != snapshot["head"]
            or request.code_patch_digest != payload_hash
        ):
            raise Denied("candidate, version, or sandbox binding mismatch")
        try:
            evidence = verify_receipt(receipt, request, key=key, trusted_runner=trusted_runner)
        except InvalidEvidence as exc:
            raise Denied(str(exc)) from exc
        if not evidence["publication_eligible"]:
            raise Denied("required sandbox check did not pass")

        events = state.audit()
        prefix_hash = State.verify(events)
        requests = {}
        entered_validation = False
        for event in events:
            if event["run_id"] != run_id:
                continue
            if event["version_id"] != version_id:
                raise Denied("foreign version in run events")
            data = json.loads(event["payload"])
            kind = event["kind"]
            if kind == "transition" and data["to"] == "VALIDATE":
                entered_validation = data["snapshot"] == snapshot["snapshot_id"]
            if kind == "request_intent":
                if (
                    entered_validation
                    or data["tool"] not in {"read", "sandbox"}
                    or data["request_id"] in requests
                ):
                    raise Denied("unexpected format route request")
                requests[data["request_id"]] = [data, "intent", None]
            elif kind in {"request_sent", "receipt"}:
                entry = requests.get(data["request_id"])
                required_prior = "intent" if kind == "request_sent" else "sent"
                if not entry or entry[1] != required_prior or entered_validation:
                    raise Denied("invalid request ordering")
                entry[1] = "sent" if kind == "request_sent" else data["status"]
                entry[2] = data
        registered = requests.get(request.request_id)
        dispatched_binding = request.binding()
        dispatched_binding.pop("request_id")
        if (
            not entered_validation
            or not registered
            or registered[0]["tool"] != "sandbox"
            or registered[0]["payload_digest"] != digest(dispatched_binding)
            or registered[1] != "success"
            or registered[2]["receipt_digest"]
            != digest(["success", receipt, registered[2]["actual"]])
            or any(entry[1] != "success" for entry in requests.values())
        ):
            raise Denied("required evidence missing from validated trace")
        replay = {
            "version_id": version_id,
            "run_id": run_id,
            "head": snapshot["head"],
            "lease_epoch": current["lease_epoch"],
            "stop_epoch": current["stop_epoch"],
            "payload_hash": payload_hash,
            "trace_prefix_hash": prefix_hash,
        }
        if not issue:
            return replay
        action_key = digest(["format", current["pr_key"], version_id, payload_hash])
        permit = replay | {
            "action_key": action_key,
            "issued_at": state.clock(),
            "candidate_tree": request.tree,
        }
        if state.db.execute(
            "SELECT 1 FROM publish_permits WHERE version_id=?", (version_id,)
        ).fetchone():
            raise Denied("publication permit already exists for version")
        state.db.execute(
            """INSERT INTO publish_permits
               (action_key,version_id,run_id,head,candidate_tree,lease_epoch,stop_epoch,
                payload_hash,trace_prefix_hash,issued_at)
               VALUES (:action_key,:version_id,:run_id,:head,:candidate_tree,
                       :lease_epoch,:stop_epoch,
                       :payload_hash,:trace_prefix_hash,:issued_at)""",
            permit,
        )
        state.event("publish_permit_issued", permit, version_id, run_id)
        return permit


def claim_format_intent(state, lease, action_key, payload, current_head):
    """Consume a permit once and persist an unresolved intent before dispatch."""
    with state.transaction():
        current = state.fenced(lease)
        permit = state.db.execute(
            "SELECT * FROM publish_permits WHERE action_key=?", (action_key,)
        ).fetchone()
        fields = ("version_id", "run_id", "lease_epoch", "stop_epoch")
        if (
            current["state"] != "PUBLISH"
            or not permit
            or permit["used_at"] is not None
            or any(permit[name] != current[name] for name in fields)
            or permit["head"] != current_head
            or permit["payload_hash"] != digest(payload)
        ):
            raise Denied("publication permit is stale, used, or mismatched")
        used_at = state.clock()
        state.db.execute(
            "UPDATE publish_permits SET used_at=? WHERE action_key=?", (used_at, action_key)
        )
        state.db.execute(
            "UPDATE versions SET state='RECONCILING' WHERE version_id=?", (current["version_id"],)
        )
        state.event(
            "publish_intent",
            {"action_key": action_key, "payload_hash": permit["payload_hash"]},
            current["version_id"],
            current["run_id"],
        )
        return dict(permit) | {"used_at": used_at}


def record_format_observation(state, action_key, *, commit_sha, parent, tree):
    """Record an immutable remote commit observation from the trusted reader."""
    if len(commit_sha) != 40 or any(char not in "0123456789abcdef" for char in commit_sha):
        raise Denied("invalid remote commit")
    with state.transaction():
        permit = state.db.execute(
            "SELECT * FROM publish_permits WHERE action_key=?", (action_key,)
        ).fetchone()
        if (
            not permit
            or permit["used_at"] is None
            or (permit["head"], permit["candidate_tree"]) != (parent, tree)
        ):
            raise Denied("remote commit does not match a dispatched format candidate")
        if permit["remote_receipt_ref"] == commit_sha:
            return
        if permit["remote_receipt_ref"] is not None:
            raise Denied("conflicting remote receipt")
        state.db.execute(
            "UPDATE publish_permits SET remote_receipt_ref=? WHERE action_key=?",
            (commit_sha, action_key),
        )
        state.event(
            "publish_receipt",
            {"action_key": action_key, "commit_sha": commit_sha, "parent": parent, "tree": tree},
            permit["version_id"],
            permit["run_id"],
        )


def verify_candidate_observation(
    receipt,
    *,
    key,
    snapshot,
    expected_tree,
    payload_hash,
    control_commit,
    run_id,
    expected_application=None,
):
    """Verify supplementary controller evidence for the exact format candidate."""
    import hashlib
    import hmac

    from .common import canonical

    record = receipt.get("record")
    signature = receipt.get("signature")
    if (
        len(key) != 32
        or not isinstance(record, dict)
        or not isinstance(signature, str)
        or not hmac.compare_digest(
            signature, hmac.new(key, canonical(record), hashlib.sha256).hexdigest()
        )
    ):
        raise Denied("invalid format candidate receipt signature")
    expected = {
        "observation_source": "protected_runner_format_candidate",
        "repository": "liyancen0305/pr-review-agent",
        "pull_request": snapshot["pr"],
        "base": snapshot["base"],
        "head": snapshot["head"],
        "requirements_digest": snapshot["requirement_digest"],
        "candidate_tree": expected_tree,
        "payload_hash": payload_hash,
        "checks": ["isolated_ruff_0_9_10", "same_python_ast", "exact_candidate_tree"],
        "control_commit": control_commit,
        "run_id": run_id,
    }
    for field, value in expected.items():
        if canonical(record.get(field)) != canonical(value):
            raise Denied("format candidate receipt mismatch: " + field)
    if expected_application is not None and canonical(record.get("application_tests")) != canonical(
        expected_application
    ):
        raise Denied("format candidate receipt mismatch: application_tests")
    image_id = record.get("image_id")
    if not (
        isinstance(image_id, str)
        and image_id.startswith("sha256:")
        and len(image_id) == 71
        and all(char in "0123456789abcdef" for char in image_id[7:])
    ):
        raise Denied("invalid format candidate receipt image")
    return digest(receipt)
