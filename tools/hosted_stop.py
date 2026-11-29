"""Exercise the deployed Stop epoch on a real, network-disabled Actions sandbox."""

import os
import subprocess
import time

from review_agent.common import digest
from tools.hosted_review import send

IMAGE = "python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"


def docker(*args, check=True):
    return subprocess.run(
        ["docker", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=15,
        check=check,
    )


def main():
    run = f"{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
    binding = {"delivery_id": os.environ["REVIEW_DELIVERY_ID"], "run_id": run}
    name = "review-stop-" + run
    with subprocess.Popen(
        [
            "docker",
            "run",
            "--rm",
            "--name",
            name,
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            "65532:65532",
            "--memory",
            "64m",
            "--pids-limit",
            "16",
            IMAGE,
            "python",
            "-I",
            "-c",
            "import time; time.sleep(120)",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as child:
        try:
            for _ in range(20):
                if child.poll() is not None:
                    raise RuntimeError("sandbox exited before claiming")
                state = docker("inspect", "--format", "{{.State.Running}}", name, check=False)
                if state.returncode == 0 and state.stdout.strip() == b"true":
                    break
                time.sleep(0.5)
            else:
                raise RuntimeError("sandbox did not start")
            start = send("stop-probe", binding | {"action": "start"})["start_epoch"]
            print("Sandbox running and ready for Stop.", flush=True)
            deadline = time.monotonic() + 85
            while time.monotonic() < deadline:
                state = send("stop-probe", binding | {"action": "poll"})
                if state["stopped"] and state["stop_epoch"] > start:
                    docker("rm", "-f", name)
                    exit_code = child.wait(timeout=12)
                    absent = docker("inspect", name, check=False).returncode != 0
                    packet = binding | {
                        "action": "finish",
                        "start_epoch": start,
                        "stop_epoch": state["stop_epoch"],
                        "cancelled": exit_code != 0,
                        "container_absent": absent,
                        "process_exit": exit_code,
                    }
                    accepted = send("stop-probe", packet)
                    if accepted["receipt_digest"] != digest(packet):
                        raise RuntimeError("cancellation receipt digest mismatch")
                    print("Sandbox termination verified and receipted.")
                    return
                time.sleep(2)
            raise RuntimeError("Stop was not observed before the deadline")
        finally:
            docker("rm", "-f", name, check=False)


if __name__ == "__main__":
    main()
