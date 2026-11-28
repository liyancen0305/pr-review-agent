"""Derive byte-exact Ruff candidates from frozen Git blobs."""

import ast
import io
import re
import subprocess
import tokenize
from pathlib import PurePosixPath

from .common import digest
from .snapshot import allowed_path, git

FORMAT_DESCRIPTIONS = {"", "apply ruff formatting", "format only"}
RUFF_VERSION = b"ruff 0.9.10"


def eligible(path):
    parts = PurePosixPath(path).parts
    filename = parts[-1] if parts else ""
    return (
        allowed_path(path)
        and filename.endswith(".py")
        and filename != "conftest.py"
        and not filename.startswith("test_")
        and not filename.endswith("_test.py")
        and not {"test", "tests"}.intersection(parts)
    )


def syntax(source):
    return ast.dump(ast.parse(source, type_comments=True))


def comments(source):
    anchors = []
    token_count = 0
    previous = None
    for token in tokenize.tokenize(io.BytesIO(source).readline):
        if token.type == tokenize.COMMENT:
            anchors.append(
                (token.string, token_count, previous is not None and previous == token.start[0])
            )
        elif token.type not in {
            tokenize.ENCODING,
            tokenize.INDENT,
            tokenize.DEDENT,
            tokenize.NEWLINE,
            tokenize.NL,
            tokenize.ENDMARKER,
        } and token.string not in {"(", ")", ","}:
            token_count += 1
            previous = token.end[0]
    return anchors


def normalized(ruff, path, source):
    return subprocess.run(
        [str(ruff), "format", "--isolated", "--stdin-filename", path, "-"],
        input=source,
        capture_output=True,
        check=True,
        timeout=10,
    ).stdout


def assess(snapshot, repo, ruff):
    """Return a candidate payload for later independent validation."""
    if (
        not snapshot.get("format_eligible")
        or snapshot["body"].strip().lower() not in FORMAT_DESCRIPTIONS
    ):
        return {"route": "review", "files": {}}
    if subprocess.check_output([str(ruff), "--version"], timeout=10).strip() != RUFF_VERSION:
        raise ValueError("unexpected Ruff version")

    raw = git(
        repo,
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--raw",
        "--abbrev=40",
        "-z",
        snapshot["merge_base"],
        snapshot["head"],
    )
    fields = iter(raw.rstrip(b"\0").split(b"\0")) if raw else iter(())
    files = {}
    try:
        for header, raw_path in zip(fields, fields, strict=True):
            match = re.fullmatch(rb":100644 100644 ([a-f0-9]{40}) ([a-f0-9]{40}) M", header)
            path = raw_path.decode("utf-8")
            if not match or not eligible(path):
                return {"route": "review", "files": {}}
            before, after = (git(repo, "cat-file", "blob", oid.decode()) for oid in match.groups())
            frozen = snapshot["sources"].get(path)
            if not frozen or frozen["digest"] != digest(after):
                return {"route": "review", "files": {}}
            if syntax(before) != syntax(after) or comments(before) != comments(after):
                return {"route": "review", "files": {}}
            candidate = normalized(ruff, path, after)
            if candidate != normalized(ruff, path, before):
                return {"route": "review", "files": {}}
            if syntax(candidate) != syntax(after) or comments(candidate) != comments(after):
                return {"route": "review", "files": {}}
            if candidate != after:
                files[path] = candidate.decode("utf-8")
    except (SyntaxError, UnicodeError, tokenize.TokenError, subprocess.CalledProcessError):
        return {"route": "review", "files": {}}
    return {"route": "format", "files": files, "payload_hash": digest(files)}


def validate_candidate(snapshot, repo, ruff, proposed):
    """Recompute the approved delta from the snapshot before any writer dispatch."""
    expected = assess(snapshot, repo, ruff)
    if expected["route"] != "format" or not expected["files"]:
        raise ValueError("no publishable format delta")
    if not isinstance(proposed, dict) or any(
        not isinstance(path, str) or not isinstance(source, str)
        for path, source in proposed.items()
    ):
        raise ValueError("invalid format candidate")
    if proposed != expected["files"]:
        raise ValueError("format candidate differs from pinned Ruff output")
    return expected["payload_hash"]
