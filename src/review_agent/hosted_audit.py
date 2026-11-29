"""Append-only event material for one hosted delivery attempt."""

import json
import time

from .common import canonical, digest
from .state import State


class HostedAudit:
    def __init__(self, run_id, snapshot_id, *, verified_events=()):
        self.run_id = run_id
        self.snapshot_id = snapshot_id
        self.events = list(verified_events)
        self.head = State.verify(self.events)

    def record(self, kind, payload):
        event = {
            "kind": kind,
            "payload": payload,
            "version_id": self.snapshot_id,
            "run_id": self.run_id,
            "time": time.time_ns(),
            "prev_hash": self.head,
        }
        self.head = digest(event)
        self.events.append(
            event
            | {
                "seq": len(self.events) + 1,
                "payload": canonical(payload).decode(),
                "event_hash": self.head,
            }
        )


class AuditedCapture(list):
    def __init__(self):
        super().__init__()
        self.audit = None

    def append(self, entry):
        super().append(entry)
        if self.audit is not None:
            self.audit.record(
                "hosted_outbound_observed",
                {key: entry[key] for key in ("ref", "sha256", "sent")},
            )

    def extend(self, entries):
        for entry in entries:
            self.append(entry)


def verify_hosted_audit(packet, *, expected_input_digest, expected_snapshot, expected_kind):
    receipt = packet["receipt"]
    events = receipt["events"]
    head = State.verify(events, receipt["event_chain_head"])
    if receipt["snapshot_id"] != expected_snapshot or any(
        event["version_id"] != expected_snapshot or event["run_id"] != packet["run_id"]
        for event in events
    ):
        raise ValueError("foreign hosted audit")
    observed = [(event["kind"], json.loads(event["payload"])) for event in events]
    manifest = [
        {key: entry[key] for key in ("ref", "sha256", "sent")}
        for entry in receipt["outbound_manifest"]
    ]
    if len(observed) < 5 or [item["ref"] for item in manifest[:2]] != [
        "coordinator-claim-url",
        "coordinator-claim-body",
    ]:
        raise ValueError("missing hosted audit")
    expected = [
        ("hosted_delivery_claimed", {"delivery_id": packet["delivery_id"]}),
        (
            "hosted_input_admitted",
            {"kind": expected_kind, "input_digest": expected_input_digest},
        ),
        ("hosted_claim_capture", {"refs": manifest[:2]}),
        *(("hosted_outbound_observed", entry) for entry in manifest[2:]),
        (
            "hosted_review_finished",
            {"status": receipt["result"]["status"], "result_digest": digest(receipt["result"])},
        ),
        (
            "hosted_receipt_prepared",
            {"outbound_manifest_digest": digest(receipt["outbound_manifest"])},
        ),
    ]
    if observed != expected:
        raise ValueError("hosted audit differs from the receipt")
    return head
