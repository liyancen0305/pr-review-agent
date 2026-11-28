"""Local P04 execution for controller-owned development fixtures."""

import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import uuid
from pathlib import Path

from .common import digest, tree_digest
from .evidence import TestRequest, sign_outer_receipt, verify_receipt
from .preflight import CANDIDATE, FIXTURE, ROOT, TEST

LAUNCHER = ROOT / "tools/preflight/isolate.py"
TEST_ID = "test_update_contract.py::test_update_rejects_negative"
CONTROL = """
def test_controls():
    import os
    import socket
    from pathlib import Path
    import pytest

    assert "RUNNER_RECEIPT_KEY" not in os.environ
    with pytest.raises(PermissionError):
        socket.socket()
    with pytest.raises(PermissionError):
        Path(__file__).with_name("pytest.ini").write_text("changed")


def test_misleading_pass():
    print("PASSED")
    assert False, "controlled failing assertion"
"""


def execute(work, snapshot, target):
    with (work.parent / f"{target.replace('::', '-')}.log").open("wb") as output:
        with subprocess.Popen(
            [
                sys.executable,
                "-I",
                str(LAUNCHER),
                str(work),
                "--readonly",
                str(snapshot),
                "-c",
                str(snapshot / "pytest.ini"),
                "--rootdir",
                str(snapshot),
                str(snapshot / target),
            ],
            cwd=work,
            env={"PATH": "/usr/bin:/bin"},
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        ) as child:
            try:
                return child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                return None
            finally:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def compare_fixture(output):
    """Run the same added test on separately staged head and candidate trees."""
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    key = secrets.token_bytes(32)
    run_id = uuid.uuid4().hex
    receipts = {}
    for variant in ("head", "candidate"):
        directory = output / variant
        snapshot = directory / "snapshot"
        work = directory / "scratch"
        shutil.copytree(FIXTURE, snapshot)
        work.mkdir()
        (snapshot / "pytest.ini").write_text("[pytest]\n")
        (snapshot / "test_update_contract.py").write_text(TEST)
        (snapshot / "test_controls.py").write_text(CONTROL)
        if variant == "candidate":
            (snapshot / "update.py").write_text(CANDIDATE)

        request = TestRequest(
            request_id=uuid.uuid4().hex,
            run_id=run_id,
            version_id=tree_digest(FIXTURE),
            recipient="local-controller",
            head=tree_digest(FIXTURE),
            tree=tree_digest(snapshot),
            profile_digest=digest(LAUNCHER.read_bytes()),
            image_digest="local-subprocess",
            fixture_digest=tree_digest(FIXTURE),
            test_patch_digest=digest(TEST.encode()),
            code_patch_digest=digest(CANDIDATE.encode() if variant == "candidate" else b""),
            test_ids=(TEST_ID,),
            entry_point="update",
            target_input={"budget": -3, "stored_budget": 12},
            assertion="reject negative budget and preserve stored value",
            expected={"budget": 12},
        )
        status = execute(work, snapshot, TEST_ID)
        if status not in (0, 1):
            raise RuntimeError(f"fixture execution failed: {variant}, exit {status}")
        observed = json.loads((work / "persisted.json").read_text())
        if status == 0 and observed == request.expected:
            outcome = "pass"
        elif status == 1 and observed != request.expected:
            outcome = "business_assertion_failure"
        else:
            raise RuntimeError(f"unverified fixture outcome: {variant}, exit {status}")

        run_record = directory / "receipt.json"
        receipt = sign_outer_receipt(
            key,
            request,
            runner_id="local-controller",
            exit_class=outcome,
            collected=[TEST_ID],
            skipped=[],
            observed=observed,
            process_exit=status,
            external_run=run_record.as_uri(),
            source="real_local_subprocess",
        )
        checked = verify_receipt(
            receipt, request, key=key, trusted_runner="local-controller", allow_development=True
        )
        run_record.write_text(json.dumps(receipt, indent=2) + "\n")
        receipts[variant] = checked
        for target in ("test_create.py", "test_controls.py::test_controls"):
            if execute(work, snapshot, target) != 0:
                raise RuntimeError(f"{variant} control failed: {target}")
        for target, expected_exit in (
            ("test_controls.py::test_misleading_pass", 1),
            ("test_controls.py::test_absent", 4),
        ):
            if execute(work, snapshot, target) != expected_exit:
                raise RuntimeError(f"{variant} negative control failed: {target}")
        if tree_digest(snapshot) != request.tree:
            raise RuntimeError("read-only snapshot changed")
    return receipts


if __name__ == "__main__":
    print(json.dumps(compare_fixture(sys.argv[1]), indent=2))
    print("Local receipt artifacts in " + sys.argv[1])
