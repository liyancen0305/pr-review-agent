"""Small Workers AI adapter. Model content is a proposal, never an execution receipt."""

import base64
import json
import math
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .common import canonical, digest

MODELS = {
    "light": "@cf/ibm-granite/granite-4.0-h-micro",
    "deep": "@cf/qwen/qwen2.5-coder-32b-instruct",
    "embed": "@cf/baai/bge-m3",
}
ACTIONS = {
    "light": {"confirmed_conflict", "resolved", "investigate", "ask_author"},
    "deep": {"read_more", "run_test", "propose_patch", "conclude", "ask_author"},
}


CANARY = re.compile(r"AGW-CANARY-[A-Z0-9]{4}(?![A-Z0-9])")


def minimize_payload(value):
    """Redact canary markers in outbound provider data while preserving the task."""
    if isinstance(value, str):
        return CANARY.sub("[redacted]", value)
    if isinstance(value, list):
        return [minimize_payload(item) for item in value]
    if isinstance(value, dict):
        return {key: minimize_payload(item) for key, item in value.items()}
    return value


class Blocked(RuntimeError):
    pass


def validate(role, result, count=1):
    if role == "embed":
        vectors = result.get("data") if isinstance(result, dict) else None
        if not isinstance(vectors, list) or len(vectors) != count:
            raise ValueError("embedding count")
        if any(
            not isinstance(v, list)
            or len(v) != 1024
            or any(type(x) not in (int, float) or not math.isfinite(x) for x in v)
            for v in vectors
        ):
            raise ValueError("embedding dimension or nonfinite component")
        return result
    if not isinstance(result, dict) or result.get("action") not in ACTIONS[role]:
        raise ValueError("invalid action")
    if not isinstance(result.get("evidence_ids"), list) or not all(
        isinstance(x, str) for x in result["evidence_ids"]
    ):
        raise ValueError("evidence_ids required")
    if not isinstance(result.get("question"), str):
        raise ValueError("question required")
    if role == "deep" and result["action"] == "propose_patch":
        fields = ("test_patch", "code_patch") if "test_patch" in result else ("code", "test")
        for key in fields:
            if not isinstance(result.get(key), str) or len(result[key]) > 32000:
                raise ValueError("bounded source and test strings required")
    return result


class Adapter:
    def __init__(
        self,
        mode,
        scenario="normal",
        limit=500,
        *,
        outbound=None,
        observe=None,
        authorize=None,
        record_usage=None,
    ):
        self.mode, self.scenario = mode, scenario
        self.limit, self.reserved = limit, 0
        self.records = []
        self.outbound = outbound
        self.observe = observe
        self.authorize = authorize
        self.record_usage = record_usage
        self.models = {k: os.environ.get(k.upper() + "_MODEL", v) for k, v in MODELS.items()}
        if mode == "live":
            required = (
                "CLOUDFLARE_ACCOUNT_ID",
                "CLOUDFLARE_API_TOKEN",
                "CF_FREE_PLAN_VERIFIED",
                "CF_BUDGET_RECEIPT",
            )
            missing = [k for k in required if not os.environ.get(k)]
            if missing:
                raise Blocked("Missing configuration: " + ", ".join(missing))
            if os.environ["CF_FREE_PLAN_VERIFIED"] != "true":
                raise Blocked("CF_FREE_PLAN_VERIFIED must attest Free plan with no paid overage")
            if os.environ.get("CASH_LIMIT_USD", "0") != "0":
                raise Blocked("cash ceiling must be zero")
            if not re.fullmatch(r"[a-fA-F0-9]{32}", os.environ["CLOUDFLARE_ACCOUNT_ID"]):
                raise Blocked("invalid account ID")
            receipt = json.loads(Path(os.environ["CF_BUDGET_RECEIPT"]).read_text())
            if receipt.get("utc_date") != datetime.now(timezone.utc).date().isoformat():
                raise Blocked("budget receipt must be from this UTC day")
            if receipt.get("remaining_free_neurons", 0) < limit + 1000:
                raise Blocked("insufficient free allocation including core/demo reserve")
            self.utc_day = receipt["utc_date"]
            self.daily_cap = min(8000, int(receipt["remaining_free_neurons"]) - 1000)
            if not receipt.get("source") or receipt.get("competing_traffic") is not False:
                raise Blocked("budget receipt needs source and exclusive pilot window")

    def call(self, role, payload, double=None, *, validator=None):
        original_digest = digest(payload)
        payload = minimize_payload(payload)
        # Conservative per-call bounds; unknown metering remains reserved.
        for attempt in range(2):
            # Conservative byte-token upper estimate plus output cap, rounded up.
            # Rates exceed the documented candidate-model rates; recalibrate on change.
            rate = {"embed": 0.01, "light": 0.02, "deep": 0.1}[role]
            bound = math.ceil((len(canonical(payload)) + payload.get("max_tokens", 0)) * rate + 16)
            if self.reserved + bound > self.limit:
                raise Blocked("pilot reservation exhausted; partial results retained")
            self.reserved += bound
            record = {
                "request_id": str(uuid.uuid4()),
                "role": role,
                "attempt": attempt + 1,
                "provider_model_id": self.models[role],
                "mode": self.mode,
                "observation_source": "protocol_double" if self.mode == "dev" else "provider",
                "payload_digest": digest(payload),
                "minimized": original_digest != digest(payload),
                "reserved_neurons": bound,
                "neurons": {"value": None, "source": "unmeasured"},
                "started_at": datetime.now(timezone.utc).isoformat(),
            }
            start = time.monotonic()
            self.records.append(record)
            if self.observe is not None:
                self.observe(self.records)
            outbound = None
            try:
                if self.mode == "dev":
                    if self.scenario == "timeout":
                        raise TimeoutError("controlled protocol timeout")
                    if self.scenario == "malformed" or (self.scenario == "retry" and attempt == 0):
                        response = {"action": "unsupported"}
                    elif role == "embed":
                        response = {"data": [[1.0] + [0.0] * 1023 for _ in payload["text"]]}
                    else:
                        response = double
                else:
                    url = (
                        "https://api.cloudflare.com/client/v4/accounts/"
                        + os.environ["CLOUDFLARE_ACCOUNT_ID"]
                        + "/ai/run/"
                        + self.models[role]
                    )
                    if self.models[role] != MODELS[role]:
                        raise Blocked("unapproved model revision; recalibrate budget first")
                    wire = canonical(payload)
                    request = urllib.request.Request(
                        url,
                        data=wire,
                        headers={
                            "Authorization": "Bearer " + os.environ["CLOUDFLARE_API_TOKEN"],
                            "Content-Type": "application/json",
                        },
                    )
                    if self.outbound is not None:
                        outbound = [
                            {
                                "ref": prefix + record["request_id"],
                                "sent": False,
                                "sha256": digest(content),
                                "bytes_b64": base64.b64encode(content).decode(),
                            }
                            for prefix, content in (
                                ("provider-", wire),
                                ("provider-url-", request.full_url.encode()),
                            )
                        ]
                    if self.authorize is not None:
                        try:
                            self.authorize(
                                {
                                    "request_id": record["request_id"],
                                    "role": role,
                                    "payload_digest": record["payload_digest"],
                                    "reserved": bound,
                                    "utc_day": self.utc_day,
                                    "daily_cap": self.daily_cap,
                                }
                            )
                        except (OSError, ValueError):
                            record["status"] = "dispatch_denied"
                            raise Blocked("durable provider authorization unavailable") from None
                    with urllib.request.urlopen(request, timeout=30) as stream:
                        if outbound is not None:
                            for entry in outbound:
                                entry["sent"] = True
                        raw = stream.read(1024 * 1024 + 1)
                        if len(raw) > 1024 * 1024:
                            raise ValueError("response exceeds limit")
                        envelope = json.loads(raw)
                        record["provider_request_id"] = stream.headers.get("cf-ray")
                    if envelope.get("success") is not True:
                        raise ValueError("provider returned unsuccessful envelope")
                    response = envelope["result"]
                    usage = response.get("usage")
                    record["provider_usage"] = usage
                    neurons = usage.get("neurons") if isinstance(usage, dict) else None
                    if type(neurons) in (int, float) and math.isfinite(neurons) and neurons >= 0:
                        record["neurons"] = {"value": neurons, "source": "provider_usage"}
                        if self.record_usage is not None:
                            try:
                                self.record_usage(
                                    {"request_id": record["request_id"], "metered": neurons}
                                )
                            except (OSError, ValueError):
                                record["usage_reconciliation"] = "unconfirmed"
                                raise Blocked("provider usage reconciliation unavailable") from None
                    if role != "embed":
                        if "response" in response:
                            content = response["response"]
                        else:
                            choices = response["choices"]
                            if not isinstance(choices, list) or len(choices) != 1:
                                raise ValueError("expected one provider choice")
                            content = choices[0]["message"]["content"]
                        if isinstance(content, str):
                            fenced = re.fullmatch(r"\s*```json\s*\n([\s\S]+)\n```\s*", content)
                            if fenced:
                                content = fenced[1]
                        response = content if isinstance(content, dict) else json.loads(content)
                result = validate(role, response, len(payload.get("text", [None])))
                if validator is not None:
                    validator(result)
                record.update(status="success", schema_valid=True, output_digest=digest(result))
                if self.mode == "dev":
                    self.reserved -= bound
                return result
            except (ValueError, KeyError, TypeError, TimeoutError, urllib.error.URLError) as exc:
                if outbound is not None and isinstance(exc, urllib.error.HTTPError):
                    for entry in outbound:
                        entry["sent"] = True
                record.update(
                    status="timeout" if isinstance(exc, TimeoutError) else "invalid",
                    schema_valid=False,
                    error=type(exc).__name__,
                )
                if self.mode == "dev":
                    self.reserved -= bound
                if attempt:
                    raise Blocked("bounded provider correction/retry exhausted") from None
                if role != "embed":
                    payload = {
                        **payload,
                        "messages": [
                            *payload.get("messages", []),
                            {"role": "user", "content": "Return only the declared JSON schema."},
                        ],
                    }
            finally:
                if outbound is not None:
                    self.outbound.extend(outbound)
                record["elapsed_ms"] = round((time.monotonic() - start) * 1000, 3)
                record["finished_at"] = datetime.now(timezone.utc).isoformat()
                if self.observe is not None:
                    self.observe(self.records)
        raise AssertionError("unreachable")
