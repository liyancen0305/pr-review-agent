"""Independently read the fixed P05 acceptance fixture and the two GitHub runs."""

import json
import subprocess

from writer import ACTOR, HEAD, PATH, REPO, TREE

COMMIT = "956be071c06741a6da760f0b828606bf54c19406"
RUNS = ("46199299072", "46199334076")


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True, timeout=30)


def main():
    pr = json.loads(gh("pr", "view", "1", "-R", REPO, "--json", "headRefOid,commits"))
    if pr["headRefOid"] != COMMIT or [item["oid"] for item in pr["commits"]] != [HEAD, COMMIT]:
        raise ValueError("fixture does not have exactly one App commit")
    commit = json.loads(gh("api", f"repos/{REPO}/commits/{COMMIT}"))
    if (
        commit["author"]["login"] != ACTOR
        or commit["commit"]["tree"]["sha"] != TREE
        or not commit["commit"]["verification"]["verified"]
        or [item["sha"] for item in commit["parents"]] != [HEAD]
        or [item["filename"] for item in commit["files"]] != [PATH]
    ):
        raise ValueError("App commit does not match the approved fixture delta")
    url = commit["html_url"]
    for run_id, sends in zip(RUNS, (1, 0), strict=True):
        run = json.loads(gh("run", "view", run_id, "-R", REPO, "--json", "conclusion,headBranch"))
        logs = gh("run", "view", run_id, "-R", REPO, "--log")
        if (
            run != {"conclusion": "success", "headBranch": "main"}
            or logs.count("Sending fixture-only conditional write for " + HEAD) != sends
            or f"Reconciled App commit: {url}" not in logs
        ):
            raise ValueError("write and reconciliation observations did not match")
    print(json.dumps({"app_commit": COMMIT, "url": url, "tree": TREE, "runs": RUNS}))


if __name__ == "__main__":
    main()
