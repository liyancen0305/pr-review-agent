"""Publish exactly one protected, commit-bound review on the P12 fixture PR."""

import hashlib
import hmac
import json
import multiprocessing
import os
import re
import time
import urllib.error
import urllib.request

from review_agent.common import canonical, digest
from review_agent.delivery import prepare_result
from tools.demo_format import publish_format
from tools.hosted_review import run_view_url, send
from tools.p05_fixture.writer import ACTOR, REPO, installation_token, request, require

PR = 2
CONTROL_REPO = "liyancen0305/pr-review-control"
BRANCH = "p12-author-fixture-head"
BASE = "p12-author-fixture-base"
FILE = "tests/fixtures/p12_author/budget.py"


def verify(receipt, key):
    record = receipt["record"]
    signature = hmac.new(key, canonical(record), hashlib.sha256).hexdigest()
    require(
        len(key) == 32 and hmac.compare_digest(receipt["signature"], signature),
        "controller signature mismatch",
    )
    require(
        record["repository"] == REPO
        and record["pr"] == PR
        and record["path"] == FILE
        and record["verified"] is True
        and all(
            re.fullmatch(r"[a-f0-9]{40}", record[key]) for key in ("base", "head", "control_commit")
        )
        and re.fullmatch(r"\d+", str(record["run_id"])),
        "author evidence scope mismatch",
    )
    expected = {"budget": 12, "label": "kept"}
    require(
        record["observations"]
        == {
            "base": {
                key: {"exit": 0, "observed": expected} for key in ("negative_budget", "empty_label")
            },
            "head": {
                "negative_budget": {"exit": 1, "observed": {"budget": -1, "label": "kept"}},
                "empty_label": {"exit": 1, "observed": {"budget": 12, "label": ""}},
            },
        },
        "protected result does not verify both regressions",
    )
    return record


def current_pr(token, record):
    pr = request(f"/repos/{REPO}/pulls/{PR}", token)
    require(
        pr["state"] == "open"
        and pr["head"]["ref"] == BRANCH
        and pr["base"]["ref"] == BASE
        and pr["head"]["repo"]["full_name"] == pr["base"]["repo"]["full_name"] == REPO
        and pr["head"]["sha"] == record["head"]
        and pr["base"]["sha"] == record["base"]
        and digest([pr["title"], pr["body"] or ""]) == record["requirements_digest"],
        "pull request changed after protected verification",
    )


def render(record, binding):
    fixture = (
        (
            "negative_budget",
            "update_budget",
            "Updating to -1 stored -1.",
            "Reject negative input before writing and assert the original budget stays 12.",
        ),
        (
            "empty_label",
            "update_label",
            "An empty label replaced the existing label.",
            "Reject the empty value before writing and assert the existing label is preserved.",
        ),
    )
    evidence = {key: {"version": binding} for key, _, _, _ in fixture}
    findings = [
        {
            "root_cause": key,
            "impact": "high",
            "location": f"{FILE} ({symbol})",
            "condition": key,
            "summary": summary,
            "author_action": action,
            "evidence_ids": [key],
        }
        for key, symbol, summary, action in fixture
    ]
    result = prepare_result(
        version=binding,
        head=record["head"],
        requirement_digest=record["requirements_digest"],
        findings=[*findings, findings[0]],
        evidence=evidence,
        reviewed_scope=[FILE],
        unreviewed_scope=[],
        deliveries=[],
        stop_reason="two independently observed failures",
        cost={"source": "no provider calls in protected verification"},
    )
    require(len(result["findings"]) == 2, "independent findings were not deduplicated")
    artifact = f"https://raw.githubusercontent.com/{CONTROL_REPO}/{record['control_commit']}/author/check.py"
    req = urllib.request.Request(artifact, headers={"User-Agent": "pr-review-agent"})
    with urllib.request.urlopen(req, timeout=15) as response:
        require(
            digest(response.read(64_001)) == record["test_digest"],
            "download differs from executed test",
        )
    report = result["comment"] + (
        f"Executed test: [download]({artifact}), SHA-256 `{record['test_digest']}`.\n\n"
        f"[Protected run](https://github.com/{CONTROL_REPO}/actions/runs/{record['run_id']}).\n"
    )
    return report + f"\n<!-- author-evidence:{digest(record)} -->"


def post_with_stop_barrier(path, token, payload, binding, initial_epoch):
    """Delay delivery of the actual transport response until the Stop fence advances."""
    context = multiprocessing.get_context("fork")
    receive, transmit = context.Pipe(duplex=False)

    def transport():
        try:
            transmit.send(request(path, token, payload, "POST"))
        finally:
            transmit.close()

    process = context.Process(target=transport)
    process.start()
    transmit.close()
    try:
        deadline = time.monotonic() + 70
        while time.monotonic() < deadline:
            state = send("author-write", binding | {"action": "status"})
            if state["stopped"] == 1 and state["stop_epoch"] > initial_epoch:
                print(f"Stop epoch {state['stop_epoch']} observed before receiving response.")
                require(receive.poll(12), "GitHub response was not observed")
                return receive.recv()
            time.sleep(2)
        raise RuntimeError("Stop was not observed before the reconciliation deadline")
    finally:
        receive.close()
        process.join(1)
        if process.is_alive():
            process.terminate()
            process.join(5)


def main():
    record = verify(
        json.loads(os.environ["AUTHOR_RECEIPT"]), bytes.fromhex(os.environ["RUNNER_RECEIPT_KEY"])
    )
    writer_run = f"{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
    binding = {"delivery_id": os.environ["REVIEW_DELIVERY_ID"], "run_id": writer_run}
    state = send("author-write", binding | {"action": "status"})
    legacy_body = render(record, binding["delivery_id"])
    run_url = run_view_url(state["snapshot_id"])
    body = legacy_body.replace(
        "\n<!-- author-evidence:", f"\n[Run view]({run_url})\n\n<!-- author-evidence:"
    )
    path = f"/repos/{REPO}/pulls/{PR}/reviews"
    payload = {"body": body, "commit_id": record["head"], "event": "COMMENT"}
    envelope = binding | {"payload_digest": digest(payload)}
    demo_format = os.environ.get("DEMO_FORMAT") == "true"
    permissions = {"pull_requests": "write"}
    if demo_format:
        permissions["contents"] = "write"
    token = installation_token(os.environ["APP_PRIVATE_KEY"], permissions=permissions)
    try:
        found = [
            review
            for review in request(path + "?per_page=100", token)
            if review["user"]["login"] == ACTOR
            and review["body"] in {body, legacy_body}
            and review["commit_id"] == record["head"]
        ]
        require(len(found) <= 1, "duplicate external reviews")
        if found:
            review = found[0]
            envelope["payload_digest"] = digest(payload | {"body": review["body"]})
        else:
            state = send("author-write", binding | {"action": "status"})
            require(
                state["pr"] == PR
                and state["head"] == record["head"]
                and state["base"] == record["base"]
                and state["is_current"] == 1
                and state["stopped"] == 0
                and digest([state["title"], state["body"]]) == record["requirements_digest"],
                "hosted delivery is stale or stopped",
            )
            current_pr(token, record)
            send(
                "author-write", envelope | {"action": "reserve", "stop_epoch": state["stop_epoch"]}
            )
            # Recheck after reserving. Failure leaves the reservation unavailable for retries.
            current_pr(token, record)
            again = send("author-write", binding | {"action": "status"})
            require(again == state, "version or Stop epoch changed before dispatch")
            send("author-write", envelope | {"action": "confirm"})
            if os.environ.get("HOLD_RECONCILIATION_FOR_STOP") == "true":
                review = post_with_stop_barrier(path, token, payload, binding, state["stop_epoch"])
            else:
                review = request(path, token, payload, "POST")
        require(
            review["user"]["login"] == ACTOR
            and review["body"] in {body, legacy_body}
            and review["commit_id"] == record["head"],
            "observed review is outside the approved scope",
        )
        accepted = send("author-write", envelope | {"action": "observe", "review_id": review["id"]})
        require(accepted["github_review_id"] == review["id"], "author observation receipt mismatch")
        print(f"Verified author review {review['html_url']}")
        if demo_format:
            current_pr(token, record)
            publish_format(record, binding, token, BRANCH)
    finally:
        try:
            request("/installation/token", token, method="DELETE")
        except urllib.error.URLError:
            print("Short-lived installation token revocation was unobserved.")


if __name__ == "__main__":
    main()
