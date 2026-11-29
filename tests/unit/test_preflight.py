import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from review_agent.preflight import ROOT, pilot
from review_agent.provider import Adapter, Blocked, validate


def test_real_pilot(tmp_path):
    record, output = pilot(output=tmp_path / "result")
    assert record["status"] == "passed", record
    assert [r["exit_class"] for r in record["receipts"]] == [
        "pass",
        "business_assertion_failure",
        "pass",
        "pass",
    ]
    assert record["persisted"]["candidate"]["budget"] == 12
    assert record["neurons"]["source"] == "unmeasured"
    assert json.loads((output / "pilot.json").read_text())["record_digest"]


@pytest.mark.parametrize("scenario", ["malformed", "timeout", "budget"])
def test_controlled_partial(scenario, tmp_path):
    record, _ = pilot(scenario=scenario, output=tmp_path / "result")
    assert record["status"] == "partial"
    assert len(record["requests"]) <= 2
    assert not record["receipts"]


def test_retry_is_bounded():
    adapter = Adapter("dev", "retry")
    result = adapter.call(
        "light", {}, {"action": "investigate", "evidence_ids": [], "question": "q"}
    )
    assert result["action"] == "investigate"
    assert [r["status"] for r in adapter.records] == ["invalid", "success"]
    assert len({r["request_id"] for r in adapter.records}) == 2


@pytest.mark.parametrize("shape", ["plain", "fenced", "object"])
def test_live_granite_chat_completion_shape(monkeypatch, shape):
    proposal = {"action": "investigate", "evidence_ids": [], "question": "q"}
    adapter = Adapter("dev")
    adapter.mode = "live"
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "a" * 32)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "fixture-only")

    class Response:
        headers = {"cf-ray": "fixture"}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self, _):
            content = json.dumps(proposal)
            if shape == "fenced":
                content = "```json\n" + content + "\n```"
            if shape == "object":
                return json.dumps({"success": True, "result": {"response": proposal}}).encode()
            return json.dumps(
                {
                    "success": True,
                    "result": {"choices": [{"message": {"content": content}}]},
                }
            ).encode()

    monkeypatch.setattr("urllib.request.urlopen", lambda *_args, **_kwargs: Response())
    assert adapter.call("light", {"messages": []}) == proposal
    assert adapter.records[0]["status"] == "success"


def test_missing_configuration(monkeypatch):
    for key in (
        "CLOUDFLARE_ACCOUNT_ID",
        "CLOUDFLARE_API_TOKEN",
        "CF_FREE_PLAN_VERIFIED",
        "CF_BUDGET_RECEIPT",
    ):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(Blocked, match="CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN"):
        Adapter("live")


@pytest.mark.parametrize("vector", [[0] * 3, [float("nan")] * 1024, [True] * 1024])
def test_invalid_embeddings(vector):
    with pytest.raises(ValueError):
        validate("embed", {"data": [vector]})


def test_local_isolation(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("development-marker")
    work = tmp_path / "sandbox"
    work.mkdir()
    run = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/preflight/isolate.py"),
            str(work),
            "--probe",
            str(secret),
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "CONTROL_TEST_SECRET": "never-visible"},
    )
    assert run.returncode == 0, run.stderr
    assert "network:denied" in run.stdout
    assert "host_file:denied" in run.stdout
    assert "credentials:empty" in run.stdout


def test_provider_packet_excludes_playbook(tmp_path):
    record, _ = pilot(scenario="budget", output=tmp_path / "result")
    assert not record["requests"]
    # Only enumerated fixture files may cross the provider boundary.
    assert (
        "implementation-prompts"
        not in Path(ROOT / "tests/fixtures/pilot/requirements.txt").read_text()
    )
