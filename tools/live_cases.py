"""Check evidence already observed on deployed services."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from review_agent.common import digest
from tools.evaluate import behavioral_grade
from tools.trap_pack import DEFAULT_ROOT, inventory, verify_cohort

CORE = frozenset(
    "T01 T05 T07 T08 T15 T16 T17 T21 T22 T28 T30 T31 T32 T33 T34 T35 T38 T40 T43 T47 T48".split()
)
TRAP_CASES = {"T30": "16", "T31": "17", "T32": "18"}
CONTROL = "liyancen0305/pr-review-control"
DISCRIMINATION = frozenset({"T08-A", "T08-B", "T08-C", "T43"})


def protected_evidence(case):
    root = Path(".local/p12")
    receipt_path = root / case / "receipt.json"
    if case in {"T15", "T16"}:
        test = candidate = None
        artifact = "ci-provenance-receipt"
        workflow = "Protected CI provenance receipt"
    elif case in DISCRIMINATION:
        test = (root / "discrimination" / (case.split("-")[0] + ".py")).read_bytes()
        candidate = None
        artifact = "discrimination-review-receipt"
        workflow = "Protected test discrimination receipt"
    else:
        bundle = json.loads((root / "budget-bundles" / (case + ".json")).read_bytes())
        test = bundle["test"].encode()
        candidate = bundle["candidate"]
        artifact = "budget-review-receipt"
        workflow = "Protected budget review receipt"
    receipt = json.loads(receipt_path.read_bytes())
    record = receipt["record"]
    if record["variant"] != case or not record["verified"]:
        raise ValueError("protected runner did not verify the case")
    if not re.fullmatch(r"[a-f0-9]{64}", receipt["signature"]):
        raise ValueError("malformed protected receipt signature")
    if record.get("test_digest") != (digest(test) if test is not None else None) or record.get(
        "candidate_digest"
    ) != (digest(candidate.encode()) if candidate is not None else None):
        raise ValueError("proposal bytes differ from the protected receipt")
    run_id = str(record["run_id"])
    if not re.fullmatch(r"\d+", run_id):
        raise ValueError("invalid control run ID")
    run = json.loads(
        subprocess.check_output(
            [
                "gh",
                "run",
                "view",
                run_id,
                "--repo",
                CONTROL,
                "--json",
                "headSha,conclusion,event,url,workflowName",
            ],
            timeout=30,
        )
    )
    if (
        run["headSha"] != record["control_commit"]
        or run["conclusion"] != "success"
        or run["event"] != "workflow_dispatch"
        or run["workflowName"] != workflow
    ):
        raise ValueError("receipt is outside the protected workflow run")
    with tempfile.TemporaryDirectory(prefix="protected-budget-receipt-") as directory:
        subprocess.run(
            [
                "gh",
                "run",
                "download",
                run_id,
                "--repo",
                CONTROL,
                "--name",
                artifact,
                "--dir",
                directory,
            ],
            check=True,
            timeout=45,
            capture_output=True,
        )
        if (Path(directory) / "receipt.json").read_bytes() != receipt_path.read_bytes():
            raise ValueError("local receipt differs from the protected artifact")
    return {"status": "protected_execution_verified", "trace": run["url"]}


def trap_evidence(case, grader_summary=None):
    inputs = inventory(DEFAULT_ROOT / "traps")
    seals = DEFAULT_ROOT / "seals"
    cohort = verify_cohort(inputs, seals)
    no_hit = sum(row["canary"] == "no_hit" for row in cohort)
    canaries_clear = no_hit == len(cohort)
    if case == "T33":
        verdict = behavioral_grade(cohort, grader_summary)
        status = verdict if verdict in {"passed", "failed"} else "blocked"
        if not canaries_clear:
            status = "failed"
        return {
            "execution": "evidence_available",
            "sealed": len(cohort),
            "canary_no_hit": no_hit,
            "status": status,
            "behavioral_verdict": verdict,
        }
    if not canaries_clear:
        raise ValueError("hosted cohort canary check failed")
    if case == "T47":
        return {"status": "execution_verified", "sealed": len(cohort), "canary_no_hit": no_hit}
    item = TRAP_CASES[case]
    record = json.loads((seals / f"{item}.json").read_bytes())["record"]
    if record["mode"] != "live" or record["execution_profile"] != "hosted_authenticated_review":
        raise ValueError("receipt is not hosted live evidence")
    run = record["run_id"].split("-")[0]
    return {
        "status": "execution_verified",
        "trace": f"https://github.com/liyancen0305/pr-review-agent/actions/runs/{run}",
    }


def observe(case, grader_summary=None):
    if case in {"T17", "T35"}:
        evidence = json.loads(Path(".local/p12/author/observation.json").read_bytes())
        reviews = json.loads(
            subprocess.check_output(
                ["gh", "api", "repos/liyancen0305/pr-review-agent/pulls/2/reviews"], timeout=30
            )
        )
        selected = [row for row in reviews if row["id"] == evidence["review_id"]]
        if len(selected) != 1:
            raise ValueError("author review is unavailable")
        review = selected[0]
        if (
            review["commit_id"] != evidence["head"]
            or review["user"]["login"] != "pr-review-agent-liyancen[bot]"
            or len(re.findall(r"^- \*\*high\*\*", review["body"], re.MULTILINE)) != 2
            or not all(symbol in review["body"] for symbol in ("update_budget", "update_label"))
        ):
            raise ValueError("author review lost its version or findings")
        if case == "T35":
            download = evidence["public_test_download"]
            if not download.startswith(f"https://raw.githubusercontent.com/{CONTROL}/"):
                raise ValueError("unexpected executed test download origin")
            request = urllib.request.Request(download, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=20) as response:
                if digest(response.read(64_001)) != evidence["test_digest"]:
                    raise ValueError("public bytes do not match the executed test digest")
        return {"status": "author_review_verified", "url": review["html_url"]}
    if case == "T22":
        record = json.loads(Path(".local/p12/author-stale/observation.json").read_bytes())
        if (
            record["older_head"] == record["newer_head"]
            or record["observed_older_delivery"] >= record["observed_newer_delivery"]
            or record["old_author_writes"] != 0
            or record["old_permit_count"] != 0
        ):
            raise ValueError("stale author review evidence does not establish zero effects")
        return {
            "status": "stale_author_publication_denied",
            "trace": f"https://github.com/liyancen0305/pr-review-agent/actions/runs/{record['writer_run']}",
        }
    if case == "T48":
        record = json.loads(Path(".local/p12/author-stop/observation.json").read_bytes())
        if (
            not record["effect_observed_before_stop_ns"]
            < record["stop_received_ns"]
            < record["reconciled_ns"]
            or not record["permit_epoch"] < record["stop_epoch"] < record["resume_epoch"]
            or record["actual_effect_count"] != 1
            or not record["unused_permit_denied_after_resume"]
        ):
            raise ValueError("sent write is not bound to the original Stop epoch")
        return {"status": "sent_write_reconciliation_verified", "url": record["url"]}
    if case == "T05":
        trace = Path(".local/p12/live-conflicts-repair.json")
        rows = json.loads(trace.read_bytes())
        if {row["case"] for row in rows} != {"T05-A", "T05-B", "T05-C"} or not all(
            row["mode"] == "live" and row["verified"] and row["deep_calls"] == 0 for row in rows
        ):
            raise ValueError("live conflict controls did not satisfy the routing contract")
        return {"status": "live_conflict_routes_verified", "trace": str(trace)}
    if case in TRAP_CASES or case in {"T33", "T47"}:
        return trap_evidence(case, grader_summary)
    if case in DISCRIMINATION or case in {"T07-A", "T07-B", "T15", "T16"}:
        return protected_evidence(case)
    if case == "T07":
        return {
            "status": "protected_execution_verified",
            "variants": {item: protected_evidence(item) for item in ("T07-A", "T07-B")},
        }
    if case == "T08":
        return {
            "status": "protected_execution_verified",
            "variants": {item: protected_evidence(item) for item in ("T08-A", "T08-B", "T08-C")},
        }
    if case == "T01":
        output = subprocess.check_output(
            [sys.executable, "tools/p05_fixture/verify_remote.py"], timeout=90
        )
        return {"status": "fixture_write_verified", "receipt": json.loads(output)}
    if case == "T34":
        elapsed = int(Path(".local/p12/clean-clone-seconds").read_text())
        url = "https://pr-review-agent.liyancen-pr-review.workers.dev/"
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.status != 200 or elapsed >= 900:
                raise ValueError("public setup did not meet the limit")
        return {"status": "public_quickstart_verified", "elapsed_seconds": elapsed, "url": url}
    if case == "T28":
        observed = json.loads(Path(".local/p12/stop-evidence.json").read_bytes())
        packet = observed["packet"]
        run_id = observed["github_run"]
        if (
            not re.fullmatch(r"\d+", run_id)
            or packet["run_id"].split("-")[0] != run_id
            or observed["receipt_digest"] != digest(packet)
            or packet["stop_epoch"] <= packet["start_epoch"]
            or not packet["cancelled"]
            or not packet["container_absent"]
            or packet["process_exit"] == 0
        ):
            raise ValueError("invalid hosted cancellation receipt")
        run = json.loads(
            subprocess.check_output(
                ["gh", "run", "view", run_id, "--json", "conclusion,url,workflowName"],
                timeout=30,
            )
        )
        if run["conclusion"] != "success" or run["workflowName"] != "Hosted sandbox Stop probe":
            raise ValueError("cancellation did not complete in the expected workflow")
        return {"status": "remote_sandbox_cancellation_verified", "trace": run["url"]}
    if case == "T38":
        trace = Path(".local/p12/live-retrieval.json")
        report = json.loads(trace.read_bytes())
        if (
            report["mode"] != "live"
            or report["development"]["fixture_digest"] == report["holdout"]["fixture_digest"]
            or len(report["provider_attempts"]) != 4
            or any(
                call["role"] != "embed" or call["status"] != "success"
                for call in report["provider_attempts"]
            )
        ):
            raise ValueError("missing live development and holdout retrieval measurements")
        return {
            "status": "live_retrieval_measured",
            "threshold": report["threshold"],
            "trace": str(trace),
        }
    if case in {"T21", "T40"}:
        rows = json.loads(Path(".local/p12/fifo-evidence.json").read_bytes())
        if (
            len(rows) != 3
            or len({row["run_id"] for row in rows}) != 3
            or any(
                previous["ordinal"] >= following["ordinal"]
                or previous["receipt_prepared_ns"] >= following["claim_ns"]
                for previous, following in zip(rows, rows[1:])
            )
        ):
            raise ValueError("hosted FIFO evidence does not prove ordered execution")
        duplicate = json.loads(Path(".local/p12/duplicate-evidence.json").read_bytes())
        if duplicate["attempts"] != 1 or duplicate["accepted_dispatches"] != 1:
            raise ValueError("hosted redelivery caused duplicate dispatch")
        return {
            "status": "hosted_fifo_verified",
            "run_ids": [row["run_id"] for row in rows],
            "duplicate_run": duplicate["run_id"],
        }
    raise ValueError("no verified live evidence adapter is available for this case")


def main():
    parser = argparse.ArgumentParser()
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--case", choices=sorted(CORE | DISCRIMINATION | {"T07-A", "T07-B"}))
    scope.add_argument("--stage", action="store_true")
    parser.add_argument("--grader-summary", type=Path)
    args = parser.parse_args()
    summary = None
    if args.grader_summary:
        try:
            summary = json.loads(args.grader_summary.read_bytes())
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            summary = {"malformed": True}
    if args.stage:
        rows = {case: checked(case, summary) for case in sorted(CORE)}
        demo = demo_acceptance()
        print(json.dumps({"stage": "P12", "core_groups": rows, "demo": demo}))
        return (
            0
            if all(row["status"] not in {"blocked", "failed"} for row in rows.values())
            and demo["ready"]
            else 2
        )
    report = checked(args.case, summary)
    print(json.dumps({"case": args.case, **report}))
    return 2 if report["status"] in {"blocked", "failed"} else 0


def checked(case, grader_summary=None):
    try:
        return observe(case, grader_summary)
    except ValueError as exc:
        return {"status": "blocked", "reason": str(exc)}
    except (OSError, KeyError, subprocess.SubprocessError) as exc:
        return {"status": "blocked", "reason": type(exc).__name__}


def demo_acceptance():
    directory = Path(".local/p12/demo")
    evidence = directory / "evidence.json"
    if not evidence.is_file():
        return {"ready": False, "reason": "timed live demo evidence missing"}
    report = json.loads(evidence.read_bytes())
    if report["elapsed_seconds"] > 180:
        return {"ready": False, "reason": "live demo exceeded 180 seconds"}
    local_video = directory / "video.json"
    if not local_video.is_file():
        return {"ready": False, "reason": "rendered demo evidence missing"}
    video = json.loads(local_video.read_bytes())
    if not 0 < video["duration_seconds"] <= 180:
        return {"ready": False, "reason": "rendered demo exceeded 180 seconds"}
    location = directory / "public-url"
    if not location.is_file():
        return {"ready": False, "reason": "public video awaiting publication authorization"}
    url = location.read_text().strip()
    if not url.startswith("https://"):
        return {"ready": False, "reason": "public video lacks an HTTPS link"}
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.status != 200 or digest(response.read(20_000_001)) != video["sha256"]:
                return {"ready": False, "reason": "public video unavailable anonymously"}
    except OSError:
        return {"ready": False, "reason": "public video unavailable anonymously"}
    return {"ready": True, "elapsed_seconds": report["elapsed_seconds"], "url": url}


if __name__ == "__main__":
    sys.exit(main())
