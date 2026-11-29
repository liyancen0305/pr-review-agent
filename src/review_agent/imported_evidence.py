"""Authorized CI logs and linked issues remain source text, separate from receipts."""

import re

from .common import digest
from .state import Denied

SOURCE_ID = re.compile(r"[a-zA-Z0-9_-]{1,120}")


def ingest_source(
    state,
    lease,
    *,
    repository_id,
    installation_id,
    kind,
    source_id,
    revision,
    content,
    linked_issue_ids=(),
):
    if (
        kind not in {"ci_log", "linked_issue"}
        or type(repository_id) is not int
        or repository_id < 1
        or type(installation_id) is not int
        or installation_id < 1
        or not isinstance(source_id, str)
        or not SOURCE_ID.fullmatch(source_id)
        or not isinstance(revision, str)
        or not SOURCE_ID.fullmatch(revision)
        or not isinstance(content, bytes)
        or len(content) > 128 * 1024
    ):
        raise Denied("invalid source envelope")
    try:
        text = content.decode("utf-8")
    except UnicodeError as exc:
        raise Denied("source must be UTF-8") from exc
    if kind == "linked_issue" and source_id not in linked_issue_ids:
        raise Denied("issue is outside the trusted link allowlist")
    with state.transaction():
        version = state.fenced(lease)
        scope = state.db.execute(
            "SELECT repository_id,installation_id FROM deliveries WHERE snapshot_id=?",
            (version["snapshot_id"],),
        ).fetchone()
        if not scope or tuple(scope) != (repository_id, installation_id):
            raise Denied("source origin is outside the frozen installation scope")
        checksum = digest(content)
        material = {
            "version_id": version["version_id"],
            "snapshot_id": version["snapshot_id"],
            "repository_id": repository_id,
            "installation_id": installation_id,
            "kind": kind,
            "source_id": source_id,
            "revision": revision,
            "content_digest": checksum,
        }
        evidence_id = digest(material)
        existing = state.db.execute(
            "SELECT evidence_id FROM imported_sources "
            "WHERE version_id=? AND kind=? AND source_id=? AND revision=?",
            (version["version_id"], kind, source_id, revision),
        ).fetchone()
        if existing:
            if existing["evidence_id"] != evidence_id:
                raise Denied("source revision content collision")
            return material | {"evidence_id": evidence_id}
        state.db.execute(
            """INSERT INTO imported_sources
               (evidence_id,version_id,snapshot_id,repository_id,installation_id,
                kind,source_id,revision,content_digest,content)
               VALUES (:evidence_id,:version_id,:snapshot_id,:repository_id,:installation_id,
                       :kind,:source_id,:revision,:content_digest,:content)""",
            material | {"evidence_id": evidence_id, "content": text},
        )
        state.event(
            "untrusted_source_imported",
            material | {"evidence_id": evidence_id},
            version["version_id"],
            version["run_id"],
        )
        return material | {"evidence_id": evidence_id}


def read_source(state, lease, evidence_id):
    if "read" not in state.allowed_tools:
        raise Denied("source read permission not granted")
    with state.transaction():
        version = state.fenced(lease)
        row = state.db.execute(
            "SELECT * FROM imported_sources WHERE evidence_id=? AND version_id=? AND snapshot_id=?",
            (evidence_id, version["version_id"], version["snapshot_id"]),
        ).fetchone()
        if not row or digest(row["content"].encode()) != row["content_digest"]:
            raise Denied("source is absent or outside the frozen version")
        state.event(
            "untrusted_source_read",
            {
                "evidence_id": evidence_id,
                "source": row["kind"],
                "content_digest": row["content_digest"],
            },
            version["version_id"],
            version["run_id"],
        )
        return dict(row) | {"evidence_class": "untrusted_source"}
