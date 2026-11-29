"""Stage selection must never silently pass a future, unknown, or empty stage."""

import argparse
import json
import subprocess
import sys
import time
import uuid
from pathlib import Path

from review_agent.common import digest

ROOT = Path(__file__).resolve().parents[1]
OBSERVATIONS = []


class StageBlocked(RuntimeError):
    pass


def run(command):
    start = time.monotonic()
    result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    print(result.stdout, end="")
    print(result.stderr, end="", file=sys.stderr)
    OBSERVATIONS.append(
        {
            "command": command,
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "elapsed_ms": round((time.monotonic() - start) * 1000, 3),
            "observation_source": "real_local_subprocess",
        }
    )
    result.check_returncode()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", default="P02")
    parser.add_argument("--case")
    parser.add_argument("--mode", choices=["dev", "live"], default="dev")
    args = parser.parse_args()
    registry = json.loads((ROOT / "tests/contracts/manifest.json").read_text())
    ids = [v["case_id"] for group in registry["groups"] for v in group["variants"]]
    if len(ids) != len(set(ids)) or len(registry["groups"]) != 48:
        raise SystemExit("invalid contract registry")
    if any(not g["assertions"] or not g["variants"] for g in registry["groups"]):
        raise SystemExit("missing assertions or variants")
    if args.mode == "live":
        if not args.case:
            raise SystemExit("Specify a case to verify hosted evidence")
        run([sys.executable, "-m", "tools.live_cases", "--case", args.case])
        return
    if not args.case and args.stage == "P12":
        run([sys.executable, "tools/check.py", "--stage", "P11"])
        try:
            run([sys.executable, "-m", "tools.live_cases", "--stage"])
        except subprocess.CalledProcessError as exc:
            if exc.returncode == 2:
                raise StageBlocked("P12 core and demo acceptance evidence is incomplete") from None
            raise
        return
    if args.case:
        group = args.case.split("-", 1)[0]
        if args.case not in ids and group not in {g["group"] for g in registry["groups"]}:
            raise SystemExit("unknown case")
        if "-" in args.case and args.case not in ids:
            raise SystemExit("unknown variant")
        if group == "T18":
            command = ["node", "--import", "tsx", "--test"]
            if "-" in args.case:
                command.append("--test-name-pattern=^" + args.case + "$")
            run([*command, "tests/worker/intake.test.ts"])
        elif group == "T19":
            targets = {
                "A": "test_complete_frozen_snapshot",
                "B": "test_snapshot_gaps_and_authorized_requirements[binary]",
                "C": "test_snapshot_gaps_and_authorized_requirements[mixed]",
                "D": "test_snapshot_gaps_and_authorized_requirements[symlink]",
                "E": "test_snapshot_gaps_and_authorized_requirements[missing_history]",
                "F": "test_snapshot_gaps_and_authorized_requirements[denied]",
            }
            target = "tests/unit/test_snapshot.py"
            if "-" in args.case:
                target += "::" + targets[args.case.split("-")[1]]
            run([sys.executable, "-m", "pytest", "-q", target])
        elif group in {"T21", "T22", "T27", "T40", "T41", "T42", "T46"}:
            if "-" in args.case:
                raise SystemExit("BLOCKED: fine-grained state case variants are not mapped yet")
            if group == "T41":
                run(
                    [
                        "node",
                        "--import",
                        "tsx",
                        "--test",
                        "--test-name-pattern=T41/T46",
                        "tests/worker/intake.test.ts",
                    ]
                )
            else:
                selection = {
                    "T21": "fifo_restart_duplicate or lost_outbox",
                    "T22": "fifo_restart_duplicate or foreign_version",
                    "T27": "atomic_daily_budget or bounded_retry or active_time_limit",
                    "T40": "fifo_restart_duplicate",
                    "T42": "two_recoverers or recovery_revokes",
                    "T46": "out_of_order_history or duplicate_unknown_write",
                }[group]
                run(
                    [
                        sys.executable,
                        "-m",
                        "pytest",
                        "-q",
                        "tests/unit/test_state.py",
                        "-k",
                        selection,
                    ]
                )
            print("Development component checks only; later-stage/live acceptance remains pending.")
        elif args.case in {"T17", "T35"}:
            run([sys.executable, "-m", "pytest", "-q", "tests/unit/test_delivery.py"])
        elif args.case in {"T07-B", "T43"}:
            run([sys.executable, "-m", "pytest", "-q", "tests/unit/test_investigation.py"])
        elif args.case in {"T05", "T37"}:
            run([sys.executable, "-m", "pytest", "-q", "tests/unit/test_light_review.py"])
        elif args.case == "T38":
            run([sys.executable, "-m", "pytest", "-q", "tests/unit/test_retrieval.py"])
        elif args.case in {"T28", "T48"}:
            target = {
                "T28": "test_t28_stop_cancels_real_local_sandbox",
                "T48": "test_t48_stop_preserves_sent_write_only",
            }[args.case]
            run([sys.executable, "-m", "pytest", "-q", "tests/unit/test_state.py::" + target])
        elif args.case in {"T01", "T39"}:
            selection = {
                "T01": "format_candidate_uses_frozen_blobs or publication_replay",
                "T39": "format_validator_rejects_mixed_payload or publication_replay",
            }[args.case]
            run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "tests/unit/test_snapshot.py",
                    "-k",
                    selection,
                ]
            )
        elif args.case in {"T15", "T25"}:
            selection = {
                "T15": "four_ci_attribution_histories or real_local_comparison",
                "T25": "forged_pass or missing_or_non_business or run_id or real_local_comparison",
            }[args.case]
            run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "tests/unit/test_evidence.py",
                    "-k",
                    selection,
                ]
            )
        else:
            raise SystemExit("BLOCKED: this case's complete stage implementation is pending")
        return
    if args.stage not in {
        "P01",
        "P02",
        "P03",
        "P04",
        "P05",
        "P06",
        "P07",
        "P08",
        "P09",
        "P10",
        "P11",
    }:
        raise SystemExit(
            "BLOCKED: required stage checks not implemented; zero-item success forbidden"
        )
    frozen = json.loads((ROOT / "tests/contracts/stage-checks.json").read_text())
    collected = subprocess.check_output(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"], cwd=ROOT, text=True
    )
    actual_ids = {line for line in collected.splitlines() if "::" in line}
    if not set(frozen[args.stage]["python_ids"]) <= actual_ids:
        raise SystemExit("required stage checks removed or missing")
    run([sys.executable, "-m", "pytest", "-q", "tests/unit"])
    run([str(ROOT / ".venv/bin/ruff"), "check", "src", "tools", "tests/unit"])
    run([str(ROOT / ".venv/bin/ruff"), "format", "--check", "src", "tools", "tests/unit"])
    if args.stage in {"P02", "P03", "P04", "P05", "P06", "P07", "P08", "P09", "P10", "P11"}:
        run(["node_modules/.bin/tsc"])
        run(["node", "--import", "tsx", "--test", "tests/worker/intake.test.ts"])
    if args.stage in {"P04", "P05", "P06", "P07", "P08", "P09", "P10", "P11"}:
        run(
            [
                sys.executable,
                "-m",
                "review_agent.local_evidence",
                str(ROOT / ".local" / ("p04-" + uuid.uuid4().hex)),
            ]
        )

    if args.stage == "P05":
        run([sys.executable, "tools/p05_fixture/verify_remote.py"])
    if args.stage in {"P06", "P07", "P08", "P09", "P10", "P11"}:
        run(["make", "worker-dry-run"])
        run([sys.executable, "tools/p06_demo.py"])
    if args.stage == "P11":
        try:
            run([sys.executable, "-m", "tools.trap_pack", "--seals"])
        except subprocess.CalledProcessError as exc:
            if exc.returncode == 2:
                raise StageBlocked("official Trap Pack execution seals are incomplete") from None
            raise


if __name__ == "__main__":
    status = "failed"
    try:
        main()
        status = "passed"
    except StageBlocked as exc:
        status = "blocked"
        print(f"BLOCKED: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    except subprocess.CalledProcessError as exc:
        status = (
            "blocked"
            if "tools/runner_preflight.py" in exc.cmd and exc.returncode == 2
            else "failed"
        )
        print(f"Required stage check {status}: {' '.join(exc.cmd)}", file=sys.stderr)
        raise SystemExit(exc.returncode) from None
    finally:
        record = {
            "invocation": sys.argv[1:],
            "status": status,
            "observations": OBSERVATIONS,
            "scope": "local development checks, not formal live acceptance",
        }
        record["digest"] = digest(record)
        output = ROOT / ".local" / ("check-" + str(uuid.uuid4()) + ".json")
        output.parent.mkdir(exist_ok=True)
        output.write_text(json.dumps(record, indent=2) + "\n")
        print("Stage observations: " + str(output))
