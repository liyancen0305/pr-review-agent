"""P04 mandatory environment gate. Never turn a missing container into a skipped pass."""

import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path


def inspect():
    result = {
        "gate": "P04 protected container execution",
        "status": "blocked",
        "observation_source": "real_local_environment",
        "checks": [],
        "blockers": [],
    }
    executable = shutil.which("docker")
    if executable is None:
        result["blockers"].append(
            "Docker executable is unavailable; no protected container run can start"
        )
    else:
        try:
            info = subprocess.run(
                [executable, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            result["checks"].append(
                {
                    "command": ["docker", "info"],
                    "returncode": info.returncode,
                    "server_version": info.stdout.strip() if info.returncode == 0 else None,
                }
            )
            if info.returncode:
                result["blockers"].append("Docker daemon is unavailable or permission denied")
        except subprocess.TimeoutExpired:
            result["blockers"].append("Docker daemon query timed out")
    image = os.environ.get("RUNNER_IMAGE", "")
    if not re.fullmatch(r"[a-zA-Z0-9./:_-]+@sha256:[a-f0-9]{64}", image):
        result["blockers"].append(
            "RUNNER_IMAGE must identify a built and reviewed image by immutable sha256 digest"
        )
    if not os.environ.get("RUNNER_RECEIPT_KEY"):
        result["blockers"].append(
            "RUNNER_RECEIPT_KEY is not configured in the protected controller"
        )
    # Readiness is not execution evidence; a subsequent actual container test is mandatory.
    if not result["blockers"]:
        result["status"] = "ready_for_execution"
    return result


if __name__ == "__main__":
    record = inspect()
    target = Path(".local") / ("runner-preflight-" + str(uuid.uuid4()) + ".json")
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(record, indent=2) + "\n")
    print(
        json.dumps(
            {"status": record["status"], "blockers": record["blockers"], "trace": str(target)}
        )
    )
    sys.exit(0 if record["status"] == "ready_for_execution" else 2)
