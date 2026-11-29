from copy import deepcopy

import pytest

from review_agent.common import digest
from review_agent.hosted_audit import verify_hosted_audit
from review_agent.state import Denied
from tools import hosted_review


def test_hosted_receipt_binds_live_events_and_latin1_source(monkeypatch):
    for name, value in {
        "REVIEW_DELIVERY_ID": "delivery-1",
        "GITHUB_RUN_ID": "12",
        "GITHUB_RUN_ATTEMPT": "1",
    }.items():
        monkeypatch.setenv(name, value)
    packet = {}

    def transport(path, data, outbound=None):
        if path == "claim":
            outbound.extend(
                {"ref": f"coordinator-claim-{part}", "sha256": digest(part), "sent": True}
                for part in ("url", "body")
            )
            return {
                "snapshot_id": "snapshot",
                "imported_source": {"kind": "txt", "content": "É", "encoding": "latin-1"},
            }
        packet.update(deepcopy(data))
        return {"receipt_digest": digest(data)}

    def review(_, outbound):
        outbound.extend([{"ref": "provider-url", "sha256": digest("wire"), "sent": True}])
        return {"status": "partial", "reason": "bounded"}

    monkeypatch.setattr(hosted_review, "send", transport)
    monkeypatch.setattr(hosted_review, "review", review)
    assert hosted_review.main() == 2
    expected = {
        "expected_input_digest": digest(bytes([0xC9])),
        "expected_snapshot": "snapshot",
        "expected_kind": "txt",
    }
    assert verify_hosted_audit(packet, **expected) == packet["receipt"]["event_chain_head"]
    tampered = deepcopy(packet)
    tampered["receipt"]["outbound_manifest"][-1]["sent"] = False
    with pytest.raises(ValueError, match="differs"):
        verify_hosted_audit(tampered, **expected)
    tampered = deepcopy(packet)
    tampered["receipt"]["events"].pop()
    with pytest.raises(Denied, match="seal"):
        verify_hosted_audit(tampered, **expected)
