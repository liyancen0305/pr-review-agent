"""Version-bound reads and deterministic two-path context selection."""

import math
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import cached_property

from .common import canonical, digest
from .evidence import verify_receipt
from .provider import validate
from .snapshot import allowed_path
from .state import State

INDEX_REV = "p07-lines-80-v1"
THRESHOLD = 0.70
TERMS = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+")
SECRET = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9_]{25,}")


class UnavailableEvidence(ValueError):
    pass


class Corpus:
    def __init__(self, snapshot, *, linked_requirements=()):
        self.version = snapshot.get("snapshot_id")
        if (
            not self.version
            or digest({k: v for k, v in snapshot.items() if k != "snapshot_id"}) != self.version
        ):
            raise UnavailableEvidence("snapshot digest mismatch")
        self.repository = snapshot["repository_id"]
        self.head = snapshot["head"]
        self.tree = snapshot["tree"]
        linked_requirements = frozenset(linked_requirements)
        self.scope = digest(sorted(linked_requirements))
        self.gaps = list(snapshot["coverage_gaps"])
        self.changed_blobs = {}
        changes = bytes.fromhex(snapshot["change_evidence_hex"])
        if digest(changes) != snapshot["change_evidence_digest"]:
            raise UnavailableEvidence("immutable change digest mismatch")
        fields = iter(changes[:-1].split(b"\0")) if changes else iter(())
        for header in fields:
            match = re.fullmatch(rb":[0-7]{6} [0-7]{6} [a-f0-9]+ ([a-f0-9]+) ([A-Z])[0-9]*", header)
            if not match:
                raise UnavailableEvidence("invalid frozen diff record")
            path = next(fields, b"")
            if match[2] in {b"R", b"C"}:
                path = next(fields, b"")
            if not path:
                raise UnavailableEvidence("frozen diff path missing")
            try:
                self.changed_blobs[path.decode("utf-8")] = match[1].decode()
            except UnicodeDecodeError:
                self.gaps.append("diff_path_not_utf8")
        self.sources = {}
        manifest = {item["path"]: item for item in snapshot["manifest"]}
        for path, record in sorted(snapshot["sources"].items()):
            entry = manifest.get(path) or {}
            if (
                not allowed_path(path)
                or entry.get("mode") != "100644"
                or entry.get("blob") != record["blob"]
                or (not path.endswith(".py") and path not in linked_requirements)
                or SECRET.search(record["text"])
                or digest(record["text"].encode()) != record["digest"]
            ):
                self.gaps.append("excluded_before_index:" + path)
                continue
            self.sources[path] = (
                record["blob"],
                record["text"].splitlines(keepends=True),
                "code" if path.endswith(".py") else "requirement",
            )

        self.gaps.extend(
            "empty_source:" + path for path, (_, lines, _) in self.sources.items() if not lines
        )

    @cached_property
    def spans(self):
        return [
            self.read(path, start, min(start + 79, len(lines)))
            for path, (_, lines, _) in self.sources.items()
            for start in range(1, len(lines) + 1, 80)
        ]

    def read(self, path, start, end):
        if not allowed_path(path) or path not in self.sources:
            raise UnavailableEvidence("path is outside the frozen permission scope")
        blob, lines, source = self.sources[path]
        if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(lines):
            raise UnavailableEvidence("invalid source range")
        actual_end = min(end, start + 79)
        text = "".join(lines[start - 1 : actual_end])
        reference = {
            "repository": self.repository,
            "version": self.version,
            "source": source,
            "path": path,
            "blob": blob,
            "line_start": start,
            "line_end": actual_end,
            "digest": digest(text.encode()),
            "index_rev": INDEX_REV,
        }
        return reference | {
            "evidence_id": digest(reference),
            "text": text,
            "clipped": actual_end < end,
        }

    def read_diff(self, path, start, end):
        reference = self.read(path, start, end)
        if not reference["blob"].startswith(self.changed_blobs.get(path, "!")):
            raise UnavailableEvidence("path has no captured head-side diff")
        return reference | {"view": "head_side_diff"}

    def read_linked_requirement(self, path, start, end):
        reference = self.read(path, start, end)
        if reference["source"] != "requirement":
            raise UnavailableEvidence("path is not a linked requirement")
        return reference


def read_ci(corpus, lease, receipt, request, **verification):
    if (
        lease["snapshot_id"] != corpus.version
        or (request.version_id, request.run_id) != (lease["version_id"], lease["run_id"])
        or request.head != corpus.head
    ):
        raise UnavailableEvidence("CI receipt belongs to another version")
    evidence = verify_receipt(receipt, request, **verification)
    reference = {
        "repository": corpus.repository,
        "version": corpus.version,
        "source": "ci",
        "digest": evidence["receipt_digest"],
    }
    return reference | {
        "evidence_id": digest(reference),
        "exit_class": evidence["exit_class"],
        "test_ids": request.test_ids,
        "observed": evidence["observed"],
    }


def terms(value):
    raw = TERMS.findall(value)
    parts = [part for word in raw for part in re.sub(r"([a-z])([A-Z])", r"\1_\2", word).split("_")]
    return {word.lower() for word in [*raw, *parts] if len(word) > 1}


def keyword_search(question, spans):
    query = terms(question)
    scores = {}
    for span in spans:
        path_hits = query & terms(span["path"])
        text_hits = query & terms(span["text"])
        if path_hits or text_hits:
            scores[span["evidence_id"]] = 2 * len(path_hits) + len(text_hits)
    return scores


def semantic_search(question, spans, embed):
    if not spans:
        return {}
    texts = [question] + [span["path"] + "\n" + span["text"] for span in spans]
    vectors = validate("embed", embed(texts), len(texts))["data"]
    norm = math.hypot(*vectors[0])
    if not norm:
        raise ValueError("empty question vector")
    query = [x / norm for x in vectors[0]]
    scores = {}
    for span, vector in zip(spans, vectors[1:], strict=True):
        norm = math.hypot(*vector)
        if not norm:
            continue
        similarity = sum(a * (b / norm) for a, b in zip(query, vector, strict=True))
        if similarity >= THRESHOLD:
            scores[span["evidence_id"]] = similarity
    return scores


def retrieve(corpus, question, embed, *, symbol=None):
    if not isinstance(question, str) or not question.strip() or len(question) > 4000:
        raise ValueError("invalid behavior question")
    if SECRET.search(question):
        raise UnavailableEvidence("question contains credential material")
    query_id = digest(
        [corpus.repository, corpus.version, corpus.scope, INDEX_REV, question, symbol]
    )
    scope = {span["evidence_id"]: span for span in corpus.spans}
    jobs = {
        "keyword": lambda: keyword_search(question, corpus.spans),
        "semantic": lambda: semantic_search(question, corpus.spans, embed),
    }
    scores, paths, completion = {}, {}, []

    def run(name):
        start = time.monotonic()
        try:
            return jobs[name](), None, round((time.monotonic() - start) * 1000, 3)
        except Exception as exc:
            # Provider errors can contain request contents. Expose only the class.
            return {}, type(exc).__name__, round((time.monotonic() - start) * 1000, 3)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {pool.submit(run, name): name for name in jobs}
        for future in as_completed(futures):
            name = futures[future]
            scores[name], error, elapsed_ms = future.result()
            completion.append(name)
            paths[name] = {
                "request_id": digest([query_id, name]),
                "error": error,
                "elapsed_ms": elapsed_ms,
                "indexed_spans": len(scope),
            }

    def location(evidence_id):
        hit = scope[evidence_id]
        return (hit["path"], hit["line_start"])

    ranks = {
        name: {
            evidence_id: index
            for index, evidence_id in enumerate(
                sorted(values, key=lambda item: (-values[item], *location(item)))[:8], 1
            )
        }
        for name, values in scores.items()
    }
    quality = {}
    symbol_rule = re.compile(r"\b" + re.escape(symbol) + r"\b") if symbol else None
    for evidence_id in ranks["keyword"].keys() | ranks["semantic"].keys():
        match = bool(symbol_rule and symbol_rule.search(scope[evidence_id]["text"]))
        fusion = sum(1 / (60 + path[evidence_id]) for path in ranks.values() if evidence_id in path)
        quality[evidence_id] = (match, fusion)
    ordered = sorted(
        quality, key=lambda item: (-quality[item][0], -quality[item][1], *location(item))
    )
    selected = []
    decisions = []
    for evidence_id, span in scope.items():
        accepted = evidence_id in ordered[:2]
        source = {
            "evidence_id": evidence_id,
            "path": span["path"],
            "blob": span["blob"],
            "line_start": span["line_start"],
            "line_end": span["line_end"],
            "keyword_rank": ranks["keyword"].get(evidence_id),
            "semantic_rank": ranks["semantic"].get(evidence_id),
            "select_reason": "selected"
            if accepted
            else ("context_limit" if evidence_id in quality else "unranked"),
            "delivered": accepted,
        }
        decisions.append(source)
        if accepted:
            selected.append(span | source | {"query_id": query_id})
    selected.sort(key=lambda span: ordered.index(span["evidence_id"]))
    focused = None
    if symbol_rule and not any(symbol_rule.search(hit["text"]) for hit in selected):
        definition = re.compile(
            r"^\s*(?:async\s+)?def\s+" + re.escape(symbol) + r"\s*\(", re.MULTILINE
        )
        matches = (hit for hit in corpus.spans if symbol_rule.search(hit["text"]))
        focused = min(
            matches,
            key=lambda hit: (
                not bool(definition.search(hit["text"])),
                hit["source"] != "code",
                hit["path"],
                hit["line_start"],
            ),
            default=None,
        )
        if focused:
            focused = focused | {"query_id": query_id, "select_reason": "focused_symbol_read"}
    return {
        "query_id": query_id,
        "index_rev": INDEX_REV,
        "threshold": THRESHOLD,
        "paths": paths,
        "completion": completion,
        "decisions": decisions,
        "selected": selected,
        "keyword_baseline": list(ranks["keyword"])[:2],
        "gaps": [
            *corpus.gaps,
            *("search_unavailable:" + name for name in sorted(paths) if paths[name]["error"]),
        ],
        "focused": focused,
        "symbol_unresolved": bool(
            symbol_rule
            and focused is None
            and not any(symbol_rule.search(hit["text"]) for hit in selected)
        ),
    }


def retrieve_with_gateway(state, lease, corpus, question, adapter, *, symbol=None):
    """Use a separately opened gateway connection inside the semantic worker."""
    if state.path == ":memory:" or lease["snapshot_id"] != corpus.version:
        raise UnavailableEvidence("gateway lease does not identify the version-bound corpus")
    gateway_config = {
        "clock": state.clock,
        "daily_limit": state.daily_limit,
        "run_limit": state.run_limit,
        "allowed_tools": state.allowed_tools,
    }
    usage = []

    def embed(texts):
        gateway = State(state.path, **gateway_config)
        try:
            payload = {"text": texts}
            bound = 2 * math.ceil(len(canonical(payload)) * 0.01 + 16)
            intent = gateway.reserve(
                lease,
                "embed",
                payload,
                bound,
                digest(
                    [lease["run_id"], corpus.version, INDEX_REV, adapter.models["embed"], payload]
                ),
            )
            gateway.sent(lease, intent["request_id"])
            start = len(adapter.records)
            try:
                result = adapter.call("embed", payload)
            except Exception:
                gateway.receipt(
                    intent["request_id"], lease["version_id"], "environment_failure", {}
                )
                raise
            finally:
                usage.extend(adapter.records[start:])
            gateway.receipt(
                intent["request_id"],
                lease["version_id"],
                "success",
                {"embedding_digest": digest(result)},
                0 if adapter.mode == "dev" else None,
            )
            return result
        finally:
            gateway.db.close()

    result = retrieve(corpus, question, embed, symbol=symbol)
    result["paths"]["semantic"]["provider_attempts"] = usage
    return result


def passage_metrics(result, relevant):
    relevant = set(relevant)
    fused = {span["evidence_id"] for span in result["selected"]}
    keyword = set(result["keyword_baseline"])
    return {
        "relevant_ids": sorted(relevant),
        "keyword_hit_ids": sorted(relevant & keyword),
        "fused_hit_ids": sorted(relevant & fused),
        "keyword_recall_at_2": len(relevant & keyword) / len(relevant) if relevant else None,
        "fused_recall_at_2": len(relevant & fused) / len(relevant) if relevant else None,
    }
