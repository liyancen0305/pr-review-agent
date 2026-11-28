"""Developer-only paired probe; freeze the input manifest before running either build."""

import json
import tempfile
from pathlib import Path

from review_agent.common import digest
from review_agent.state import Denied, State

manifest = json.loads(
    Path(__file__)
    .resolve()
    .parents[1]
    .joinpath("tests/contracts/fresh-clock-cases.json")
    .read_text()
)
results = []
for case in manifest["cases"]:
    with tempfile.TemporaryDirectory() as directory:
        state = State(Path(directory) / "state.sqlite", clock=lambda: case["timestamp"])
        state.enqueue("development-repo/1", "delivery", "frozen-snapshot")
        lease = state.claim("development-repo/1", "worker")
        state.transition(lease, "PARTIAL", "control complete", "frozen-snapshot")
        events = state.audit()
        try:
            State.verify(events)
            outcome = "passed"
        except Denied:
            outcome = "failed"
        results.append(
            {
                "id": case["id"],
                "expected": case["expected"],
                "observed": outcome,
                "events": events,
                "observation_source": "real_local_sqlite",
            }
        )
print(json.dumps({"manifest_digest": digest(manifest), "results": results}, indent=2))
