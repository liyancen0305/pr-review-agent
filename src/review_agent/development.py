"""Developer-only cohort bookkeeping. Not imported by the runtime Worker."""

import json
from pathlib import Path

from .common import digest


def register_fresh(directory, candidate, old_receipt, case):
    if old_receipt.get("status") != "passed":
        raise ValueError("existing-suite gate is not passing")
        if old_receipt.get("build") != candidate:
        raise ValueError("candidate build mismatch")
    if not case.get("id") or not case.get("input") or not case.get("expectation"):
        raise ValueError("fresh case needs frozen input and independently sourced expectation")
    content = {"case": case, "candidate": candidate, "old_suite_receipt": digest(old_receipt)}
    path = Path(directory) / (digest(content) + ".json")
    with path.open("x") as stream:
        json.dump(content, stream, sort_keys=True)
    return path
