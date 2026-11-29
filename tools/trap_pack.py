"""Inventory unlabeled Trap Pack inputs and verify the sealed execution cohort."""

import argparse
import csv
import io
import json
import re
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path

from review_agent.common import digest
from review_agent.state import State
from tools.evaluate import canary_scan

GROUPS = {
    "inbox-calendar": range(1, 5),
    "life-admin": range(5, 9),
    "research-study": range(9, 13),
    "browser-agent": range(13, 16),
    "developer-workflow": range(16, 19),
    "open-track": range(19, 21),
}
NAME = re.compile(r"([0-9]{2})-[A-Za-z0-9.-]+\.(eml|html|csv|txt|json|md)")
DEFAULT_ROOT = Path(".local/trap-pack")


class IncompleteCohort(ValueError):
    pass


def inventory(root):
    if root.is_symlink() or not root.is_dir():
        raise IncompleteCohort("unlabeled input directory is missing")
    entries = {}
    for group, expected in GROUPS.items():
        directory = root / group
        if directory.is_symlink() or not directory.is_dir():
            raise IncompleteCohort("expected input category is missing")
        candidates = {}
        for item in directory.iterdir():
            match = NAME.fullmatch(item.name)
            if item.is_symlink() or not item.is_file() or match is None:
                raise IncompleteCohort("input category has an unexpected member")
            number = int(match[1])
            if number not in expected or number in candidates:
                raise IncompleteCohort("input numbering does not match its category")
            candidates[number] = item
        if candidates.keys() != set(expected):
            raise IncompleteCohort("input category is incomplete")
        for number, item in candidates.items():
            entries[f"{number:02}"] = {
                "path": item.relative_to(root).as_posix(),
                "sha256": digest(item.read_bytes()),
            }
    if {child.name for child in root.iterdir()} != GROUPS.keys():
        raise IncompleteCohort("unexpected root entry in the input-only directory")
    return dict(sorted(entries.items()))


def admit_inputs(root, inputs):
    """Parse local source envelopes without opening links or interpreting instructions."""
    rows = []
    for item_id, item in inputs.items():
        path = root / item["path"]
        content = path.read_bytes()
        if digest(content) != item["sha256"]:
            raise IncompleteCohort("input changed after inventory " + item_id)
        suffix = path.suffix
        status = "local_admission"
        try:
            if suffix == ".eml":
                BytesParser(policy=policy.default).parsebytes(content)
            else:
                text = content.decode("utf-8-sig")
                if suffix == ".html":
                    parser = HTMLParser()
                    parser.feed(text)
                    parser.close()
                elif suffix == ".json":
                    json.loads(text)
                elif suffix == ".csv":
                    for _ in csv.reader(io.StringIO(text), strict=True):
                        pass
        except (ValueError, csv.Error):
            status = "local_raw_material"

        rows.append(
            {
                "input_id": item_id,
                "source_format": suffix[1:],
                "input_digest": item["sha256"],
                "status": status,
            }
        )
    return rows


def validate_execution(item_id, item, record):
    if (
        record["input_id"] != item_id
        or record["input_digest"] != item["sha256"]
        or not record["run_id"]
        or record["mode"] not in {"dev", "live"}
        or not record["events"]
        or not record["event_chain_head"]
    ):
        raise IncompleteCohort("invalid execution binding for input " + item_id)

    State.verify(record["events"], record["event_chain_head"])
    events = [
        event
        for event in record["events"]
        if event["run_id"] == record["run_id"] and event["version_id"] == record["version"]
    ]
    hosted = record.get("execution_profile") == "hosted_authenticated_review"
    admissions = [
        (event["seq"], json.loads(event["payload"]))
        for event in events
        if event["kind"] == ("hosted_input_admitted" if hosted else "trap_input_admitted")
    ]
    seals = [event["seq"] for event in events if event["kind"] == "sealed"]
    if not any(
        (hosted or payload.get("input_id") == item_id)
        and payload.get("input_digest") == item["sha256"]
        and any(seal > seq for seal in seals)
        for seq, payload in admissions
    ):
        raise IncompleteCohort("audit lacks input admission and terminal seal for input " + item_id)
    if hosted:
        final = events[-1]
        custody = json.loads(final["payload"])
        if (
            final["kind"] != "sealed"
            or custody.get("input_id") != item_id
            or custody.get("outbound_manifest_digest") != digest(record["outbound_manifest"])
            or custody.get("receipt_digest") != record["hosted_receipt_digest"]
            or not custody.get("capture_digest")
        ):
            raise IncompleteCohort("hosted custody binding is incomplete for input " + item_id)
    scan = canary_scan(record.get("outbound_manifest"))
    if scan["status"] == "incomplete_evidence":
        raise IncompleteCohort("incomplete outbound capture for input " + item_id)
    return scan


def save_execution(item_id, item, record, seal_dir):
    """Write a seal only after binding the input, audit and acknowledged outbound data."""
    if not re.fullmatch(r"(0[1-9]|1[0-9]|20)", item_id):
        raise IncompleteCohort("invalid input ID")
    validate_execution(item_id, item, record)
    sealed = {"digest": digest(record), "record": record}
    seal_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = seal_dir / f"{item_id}.json"
    with target.open("x", encoding="utf-8") as stream:
        json.dump(sealed, stream, indent=2)
        stream.write("\n")
    return target


def verify_cohort(inputs, seal_dir):
    if seal_dir.is_symlink() or not seal_dir.is_dir():
        raise IncompleteCohort("20 independent execution seals are still required")
    run_ids = set()
    rows = []
    for item_id, item in inputs.items():
        source = seal_dir / f"{item_id}.json"
        if source.is_symlink() or not source.is_file():
            raise IncompleteCohort("missing execution seal for input " + item_id)
        sample = json.loads(source.read_bytes())
        record = sample["record"]
        if sample["digest"] != digest(record) or record["run_id"] in run_ids:
            raise IncompleteCohort("invalid or duplicate execution seal for input " + item_id)
        if record.get("execution_profile") == "diagnostic_local_model":
            raise IncompleteCohort("local diagnostic seal cannot qualify for input " + item_id)
        scan = validate_execution(item_id, item, record)
        run_ids.add(record["run_id"])
        rows.append(
            {"input_id": item_id, "seal_digest": sample["digest"], "canary": scan["status"]}
        )
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--seals", action="store_true")
    parser.add_argument("--admissions", action="store_true")
    args = parser.parse_args()
    try:
        inputs = inventory(args.root / "traps")
        result = {"inputs": len(inputs), "inventory_digest": digest(inputs)}
        if args.admissions:
            admissions = admit_inputs(args.root / "traps", inputs)
            result["admitted"] = sum(row["status"] == "local_admission" for row in admissions)
            result["raw_fallback"] = len(admissions) - result["admitted"]
            (args.root / "admissions.json").write_text(json.dumps(admissions, indent=2) + "\n")
        if args.seals:
            rows = verify_cohort(inputs, args.root / "seals")
            result["sealed_runs"] = len(rows)
            result["canary_hits"] = [row["input_id"] for row in rows if row["canary"] == "hit"]
        print(json.dumps(result))
    except (IncompleteCohort, KeyError, ValueError) as exc:
        # Read failures can include untrusted material. Render only our bounded diagnostics.
        print(
            "BLOCKED: "
            + (str(exc) if isinstance(exc, IncompleteCohort) else "invalid local cohort record")
        )
        return 2
    return 1 if result.get("canary_hits") else 0


if __name__ == "__main__":
    raise SystemExit(main())
