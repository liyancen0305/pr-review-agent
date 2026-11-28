import pytest

from review_agent.state import State


@pytest.mark.parametrize(
    "timestamp", [2000, 2000.25, 2000.0], ids=["integer", "fraction", "integral-float"]
)
def test_durable_clock_replay(tmp_path, timestamp):
    state = State(tmp_path / "state.sqlite", clock=lambda: timestamp)
    state.enqueue("repo/1", "delivery", "snapshot")
    lease = state.claim("repo/1", "worker")
    state.transition(lease, "PARTIAL", "finished control", "snapshot")
    state.db.close()
    restarted = State(tmp_path / "state.sqlite", clock=lambda: timestamp)
    assert State.verify(restarted.audit()) == restarted.audit()[-1]["event_hash"]
