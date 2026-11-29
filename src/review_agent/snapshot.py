"""Read immutable local Git objects. No checkout, hooks, network fetch or global corpus scan."""

import re
import subprocess
from pathlib import Path, PurePosixPath

from .common import digest

DENIED = {
    "docs/implementation-prompts.md",
    "README.md",
    "AGENT.md",
    "SAFETY.md",
    "tools/evaluate.py",
    "tools/trap_pack.py",
    "tools/grade_hosted_pack.py",
    "tools/hosted_seal.py",
    "tests/unit/test_offline_evaluation.py",
}
DENIED_PREFIX = ("tests/evaluation/", "tests/contracts/", "tests/trap-pack/", "traces/", ".")


def allowed_path(path):
    p = PurePosixPath(path)
    return (
        bool(path)
        and not p.is_absolute()
        and ".." not in p.parts
        and "\\" not in path
        and (
            str(p) == path
            and path not in DENIED
            and not path.startswith(DENIED_PREFIX)
            and all(not part.startswith(".") for part in p.parts)
            and not any(
                word in path.lower() for word in ("secret", "credential", "expected.md", ".pem")
            )
        )
    )


def git(repo, *args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", "-C", str(repo), *args],
        stderr=subprocess.DEVNULL,
    )


def raw_changes(repo, merge_base, head):
    return git(
        repo,
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--abbrev=40",
        "--raw",
        "-z",
        merge_base,
        head,
    )


def freeze(repo, base, head, title, body, *, repository_id=1, pr=1, linked=()):
    if not all(re.fullmatch(r"[a-f0-9]{40}", value) for value in (base, head)):
        raise ValueError("full commit SHAs required")
    repo = Path(repo).resolve(strict=True)
    gaps = []
    manifest = []
    sources = {}
    linked = set(linked)
    try:
        tree = git(repo, "rev-parse", head + "^{tree}").decode().strip()
        merge_base = git(repo, "merge-base", base, head).decode().strip()
        entries = git(repo, "ls-tree", "-rz", "--full-tree", head).split(b"\0")
        changes = raw_changes(repo, merge_base, head)
    except subprocess.CalledProcessError:
        return {
            "head": head,
            "base": base,
            "coverage_gaps": ["missing_history"],
            "format_eligible": False,
            "title": title,
            "body": body,
        }
    for entry in entries:
        if not entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        mode, kind, blob = meta.decode().split()
        try:
            path = raw_path.decode("utf-8")
        except UnicodeDecodeError:
            gaps.append("non_utf8_path")
            continue
        item = {"path": path, "mode": mode, "blob": blob}
        manifest.append(item)
        if not allowed_path(path):
            gaps.append("excluded:" + path)
            continue
        if mode != "100644" or kind != "blob":
            gaps.append("unsupported_mode:" + path)
            continue
        if not path.endswith(".py") and path not in linked:
            gaps.append("unsupported_language_or_unlinked:" + path)
            continue
        try:
            size = int(git(repo, "cat-file", "-s", blob))
            if size > 128 * 1024:
                gaps.append("oversize:" + path)
                continue
            data = git(repo, "cat-file", "blob", blob)
            if b"\0" in data:
                raise UnicodeDecodeError("utf-8", data, 0, 1, "binary")
            sources[path] = {"blob": blob, "text": data.decode("utf-8"), "digest": digest(data)}
        except (subprocess.CalledProcessError, UnicodeDecodeError):
            gaps.append("missing_or_binary:" + path)
    for path in sorted(linked - sources.keys()):
        gaps.append("linked_requirement_unavailable:" + path)
    records = changes[:-1].split(b"\0") if changes else []
    available_paths = {path.encode() for path in sources}
    # Preserve exact requirement text; paragraphs are references, not inferred gold labels.
    clauses = [
        {"clause_id": digest([i, line]), "line": i, "text": line}
        for i, line in enumerate(body.splitlines(), 1)
        if line.strip()
    ]
    result = {
        "repository_id": repository_id,
        "pr": pr,
        "base": base,
        "merge_base": merge_base,
        "head": head,
        "tree": tree,
        "title": title,
        "body": body,
        "requirement_digest": digest([title, body]),
        "clause_refs": clauses,
        "manifest": manifest,
        "manifest_digest": digest(manifest),
        "coverage_gaps": gaps,
        "sources": sources,
        "change_evidence_digest": digest(changes),
        "change_evidence_hex": changes.hex(),
        "format_eligible": all(path in available_paths for path in records[1::2]),
    }
    result["snapshot_id"] = digest(result)
    return result
