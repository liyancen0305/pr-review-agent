"""Run the two live demo segments with the operator's existing authenticated tools."""

import argparse
import hashlib
import hmac
import json
import re
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from review_agent.common import canonical, digest

REPO = "liyancen0305/pr-review-agent"
CONTROL = "liyancen0305/pr-review-control"
WORKER = "https://pr-review-agent.liyancen-pr-review.workers.dev"
D1 = (
    "https://api.cloudflare.com/client/v4/accounts/a67c52023e10e81942f597c8a86175d9/"
    "d1/database/1096d903-04e6-481f-a569-9f1eda7f7d16/query"
)
KEYS = Path("~/.config/pr-review-agent").expanduser()
BRANCH = "p12-author-fixture-head"


def cli(*args):
    return subprocess.check_output(args, text=True, timeout=45).strip()


def post(url, token, body):
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "User-Agent": "PR-Review-Coordinator/1.0",
        },
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def query(sql, params=()):
    result = post(
        D1,
        (KEYS / "cloudflare.token").read_text().strip(),
        canonical({"sql": sql, "params": list(params)}),
    )
    return result["result"][0]["results"]


def wait(check, seconds=85):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(2)
    raise RuntimeError("live demo observation deadline expired")


def dispatch(workflow, repo, fields):
    finished = subprocess.run(
        ["gh", "workflow", "run", workflow, "--repo", repo, "--ref", "main", "--json"],
        input=json.dumps(fields),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    match = re.search(r"/actions/runs/(\d+)", finished.stdout)
    if not match:
        raise RuntimeError("GitHub did not return the workflow run ID")
    return match[1]


def success(repo, run, *, retry_rate_limit=False):
    retried = False

    def check():
        nonlocal retried
        state = json.loads(
            cli("gh", "run", "view", run, "--repo", repo, "--json", "status,conclusion")
        )
        if state["status"] != "completed":
            return None
        if state["conclusion"] != "success":
            if retry_rate_limit and not retried:
                diagnostics = cli("gh", "run", "view", run, "--repo", repo, "--log-failed")
                if "rate limit exceeded" in diagnostics.lower():
                    cli("gh", "run", "rerun", run, "--repo", repo)
                    retried = True
                    print("GitHub rate-limited intake. Retrying the same head.", flush=True)
                    time.sleep(2)
                    return None
            raise RuntimeError(f"workflow {run} concluded {state['conclusion']}")
        return True

    wait(check)


def verify_receipt(row):
    raw = row["receipt"].encode()
    key = (KEYS / "actions-coordinator.secret").read_bytes().strip()
    expected = "sha256=" + hmac.new(key, raw, hashlib.sha256).hexdigest()
    if digest(raw) != row["receipt_digest"] or not hmac.compare_digest(
        expected, row["receipt_signature"]
    ):
        raise ValueError("private receipt failed authentication")
    return json.loads(raw)


def main_demo(checkout, *, visual=False, on_snapshot=None):
    if cli("git", "-C", str(checkout), "branch", "--show-current") != BRANCH:
        raise ValueError("use the dedicated author fixture checkout")
    if cli("git", "-C", str(checkout), "status", "--porcelain"):
        raise ValueError("fixture checkout must be clean")
    if visual:
        from tools.demo_format import BEFORE, PATH

        (checkout / PATH).write_bytes(BEFORE)
        cli("git", "-C", str(checkout), "add", "--", PATH)
    cli("git", "-C", str(checkout), "commit", "--allow-empty", "-m", "Run live author demo")
    head = cli("git", "-C", str(checkout), "rev-parse", "HEAD")
    print(f"Push fixture PR #2 at {head[:12]}", flush=True)
    cli("git", "-C", str(checkout), "push", "origin", BRANCH)

    if on_snapshot is not None:
        snapshots = wait(
            lambda: query(
                "SELECT s.snapshot_id FROM deliveries d JOIN snapshots s USING(snapshot_id) "
                "WHERE d.pr=2 AND s.head=? ORDER BY d.rowid LIMIT 1",
                [head],
            )
        )
        on_snapshot(snapshots[0]["snapshot_id"])

    def hosted():
        rows = query(
            "SELECT d.delivery_id,s.snapshot_id,h.run_id,h.receipt,h.receipt_digest,"
            "h.receipt_signature "
            "FROM deliveries d JOIN snapshots s USING(snapshot_id) "
            "JOIN hosted_reviews h USING(delivery_id) "
            "WHERE d.pr=2 AND s.head=? AND h.receipt IS NOT NULL",
            [head],
        )
        return rows[0] if rows else None

    row = wait(hosted)
    receipt = verify_receipt(row)
    attempts = receipt["receipt"]["result"].get("provider_attempts", [])
    usage = [(attempt.get("provider_usage") or {}).get("neurons") for attempt in attempts]
    billable = [value for value in usage if isinstance(value, (float, int))]
    print(f"GitHub webhook -> Worker -> Queue -> hosted run {row['run_id']}", flush=True)
    print(
        f"Signed intake review receipt {row['receipt_digest'][:16]}. "
        f"Provider-reported cost {sum(billable):.2f} Neurons across "
        f"{len(billable)}/{len(attempts)} calls.",
        flush=True,
    )

    def phase(name, actions_run):
        if visual:
            packet = canonical(
                {
                    "delivery_id": row["delivery_id"],
                    "run_id": row["run_id"],
                    "phase": name,
                    "actions_run": actions_run,
                }
            )
            key = (KEYS / "actions-coordinator.secret").read_bytes().strip()
            signature = "sha256=" + hmac.new(key, packet, hashlib.sha256).hexdigest()
            request = urllib.request.Request(
                WORKER + "/coordinator/demo-phase",
                packet,
                headers={
                    "Content-Type": "application/json",
                    "X-Coordinator-Signature": signature,
                    "User-Agent": "PR-Review-Coordinator/1.0",
                },
            )
            with urllib.request.urlopen(request, timeout=8) as response:
                if not json.load(response)["accepted"]:
                    raise ValueError("live demo phase not accepted")

    control = dispatch("author-receipt.yml", CONTROL, {"pr_number": "2", "expected_head": head})
    print(f"Protected verification run {control} started", flush=True)
    phase("protected_verification", control)
    success(CONTROL, control, retry_rate_limit=True)
    with tempfile.TemporaryDirectory(prefix="p12-live-demo-") as directory:
        cli(
            "gh",
            "run",
            "download",
            control,
            "--repo",
            CONTROL,
            "--name",
            "author-review-receipt",
            "--dir",
            directory,
        )
        raw = (Path(directory) / "receipt.json").read_text()
    proof = json.loads(raw)["record"]
    if not proof["verified"] or proof["head"] != head:
        raise ValueError("protected runner did not verify this head")
    print("Protected tests observed both independent persistence regressions.", flush=True)
    fields = {"delivery_id": row["delivery_id"], "receipt": raw}
    if visual:
        fields["demo_format"] = "true"
    writer = dispatch("p12-author.yml", REPO, fields)
    phase("author_delivery", writer)
    success(REPO, writer)
    reviews = json.loads(cli("gh", "api", f"repos/{REPO}/pulls/2/reviews"))
    (review,) = [
        item
        for item in reviews
        if item["commit_id"] == head and item["user"]["login"] == "pr-review-agent-liyancen[bot]"
    ]
    if len(re.findall(r"^- \*\*high\*\*", review["body"], re.MULTILINE)) != 2:
        raise ValueError("the author review did not deliver both findings")
    print(f"Two findings and executed test: {review['html_url']}", flush=True)
    format_commit = None
    if visual:
        from tools.demo_format import MESSAGE, PATH

        pr = json.loads(cli("gh", "api", f"repos/{REPO}/pulls/2"))
        oid = pr["head"]["sha"]
        commit = json.loads(cli("gh", "api", f"repos/{REPO}/commits/{oid}"))
        run_url = f"{WORKER}/runs/{row['snapshot_id']}"
        if (
            commit["author"]["login"] != "pr-review-agent-liyancen[bot]"
            or [p["sha"] for p in commit["parents"]] != [head]
            or [f["filename"] for f in commit["files"]] != [PATH]
            or commit["commit"]["message"] != f"{MESSAGE}\n\nRun view: {run_url}"
        ):
            raise ValueError("same-PR formatting commit did not match the demo run")
        format_commit = commit["html_url"]
        phase("published", writer)
    else:
        print("Earlier verified formatting commit: 956be071c067", flush=True)
    return {
        "head": head,
        "snapshot": row["snapshot_id"],
        "delivery": row["delivery_id"],
        "format_commit": format_commit,
        "hosted_run": row["run_id"],
        "control_run": control,
        "writer_run": writer,
        "author_review": review["html_url"],
    }


def stop_demo():
    delivery = "729e1802-eb7d-11f1-96ed-9018fd1ae50e"
    workflow = dispatch("hosted-stop.yml", REPO, {"delivery_id": delivery})
    run = workflow + "-1"
    print(f"Starting the hosted sandbox Stop probe {workflow}", flush=True)
    sql = (
        "SELECT start_epoch,receipt,receipt_digest,receipt_signature "
        "FROM hosted_stop_probes WHERE run_id=?"
    )
    (ready,) = wait(lambda: query(sql, [run]))
    (control,) = query("SELECT stopped,stop_epoch FROM control WHERE singleton=1")
    (pending,) = query("SELECT count(*) AS total FROM outbox WHERE status='pending'")
    if control["stopped"] or control["stop_epoch"] != ready["start_epoch"] or pending["total"]:
        raise ValueError("Stop probe is not isolated from other live work")
    stop_key = (KEYS / "worker-stop.token").read_text().strip()
    print("Remote container is running. Sending authenticated Stop.", flush=True)
    stopped = post(WORKER + "/operator/stop", stop_key, b"")
    try:
        if not stopped["stopped"] or stopped["stop_epoch"] <= ready["start_epoch"]:
            raise ValueError("Stop epoch did not advance")

        def receipt():
            (row,) = query(sql, [run])
            return row if row["receipt"] else None

        packet = verify_receipt(wait(receipt, 35))
        if not packet["cancelled"] or not packet["container_absent"] or packet["process_exit"] == 0:
            raise ValueError("the remote container cancellation was not proved")
        print(f"Remote container absent. Process exited {packet['process_exit']}.", flush=True)
        print(f"Signed Stop observation from Actions run {workflow}.", flush=True)
    finally:
        resumed = post(WORKER + "/operator/resume", stop_key, b"")
    print(f"Service resumed at epoch {resumed['stop_epoch']}.", flush=True)
    return {"stop_run": workflow, "stop_epoch": stopped["stop_epoch"], "receipt": packet}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    started = time.monotonic()
    main_result = main_demo(args.checkout)
    stop_result = stop_demo()
    report = main_result | stop_result | {"elapsed_seconds": round(time.monotonic() - started, 2)}
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Live demo elapsed: {report['elapsed_seconds']:.1f} seconds.", flush=True)


if __name__ == "__main__":
    main()
