"""Publish a deterministic, commit-bound abstention for invalid Python."""

import ast
import os
import re
from pathlib import Path

from review_agent.common import digest
from review_agent.retrieval import Corpus
from review_agent.snapshot import freeze, git
from tools.p05_fixture.writer import request, require


def invalid_python(snapshot):
    corpus = Corpus(snapshot)
    for path in sorted(corpus.changed_blobs):
        entry = corpus.sources.get(path)
        if entry is None or entry[2] != "code" or entry[0] != corpus.changed_blobs[path]:
            continue
        try:
            ast.parse("".join(entry[1]), filename=path, type_comments=True)
        except SyntaxError as exc:
            return {"path": path, "line": exc.lineno, "kind": type(exc).__name__}
    return None


def publish(binding, pr, expected_head, token, repository):
    from tools import hosted_review

    require(re.fullmatch(r"[\w.-]+/[\w.-]+", repository), "invalid repository")
    require(pr > 0 and re.fullmatch(r"[a-f0-9]{40}", expected_head), "invalid PR scope")
    state = hosted_review.send("author-write", binding | {"action": "status"})
    require(state["pr"] == pr and state["head"] == expected_head, "delivery does not match PR/head")
    require(state["is_current"] == 1 and state["stopped"] == 0, "delivery is stale or stopped")
    print(f"Worker confirmed delivery {binding['delivery_id']} for PR #{pr} at {expected_head}.")
    path = f"/repos/{repository}/pulls/{pr}"
    repo = Path.cwd()
    snapshot = freeze(repo, state["base"], expected_head, state["title"], state["body"], pr=pr)
    require("snapshot_id" in snapshot, "frozen Git objects are unavailable")

    def check_current():
        current = request(path, token)
        require(
            current["state"] == "open"
            and current["head"]["sha"] == expected_head
            and current["title"] == state["title"]
            and (current["body"] or "") == state["body"],
            "GitHub PR no longer matches the signed delivery",
        )

        # The parser result depends only on the authored change.
        base = current["base"]["sha"]
        require(re.fullmatch(r"[a-f0-9]{40}", base), "invalid current target")
        if base != state["base"]:
            require(
                git(repo, "merge-base", base, expected_head).decode().strip()
                == snapshot["merge_base"],
                "GitHub PR merge base changed",
            )

    check_current()
    finding = invalid_python(snapshot)
    require(finding, "no independently confirmed Python syntax error")
    location = finding["path"]
    require(re.fullmatch(r"[\w./-]+", location), "unsupported review location")
    body = (
        f"**Review abstention**\n\n"
        f"The Python parser reports `{finding['kind']}` in "
        f"`{location}:{finding['line']}` on `{expected_head[:12]}`. "
        "Please fix the indentation or syntax and update the PR. "
        "Ruff requires valid Python to verify a formatting-only change, "
        "so the agent made no commit.\n\n"
        f"[Run view]({hosted_review.run_view_url(state['snapshot_id'])})\n\n"
        f"<!-- hosted-abstention:{binding['delivery_id']} -->"
    )
    payload = {"body": body, "commit_id": expected_head, "event": "COMMENT"}
    envelope = binding | {"payload_digest": digest(payload)}

    legacy_body = body.replace(
        f"[Run view]({hosted_review.run_view_url(state['snapshot_id'])})\n\n", ""
    )

    def matches(review):
        return (
            review["user"]["login"] == "github-actions[bot]"
            and review["body"] in {body, legacy_body}
            and review["commit_id"] == expected_head
        )

    reviews = []
    for page in range(1, 11):
        batch = request(f"{path}/reviews?per_page=100&page={page}", token)
        reviews.extend(review for review in batch if matches(review))
        if len(batch) < 100:
            break
    else:
        raise RuntimeError("review history exceeds reconciliation limit")
    require(len(reviews) <= 1, "duplicate abstentions")
    if reviews:
        review = reviews[0]
        envelope["payload_digest"] = digest(payload | {"body": review["body"]})
    else:
        hosted_review.send(
            "author-write", envelope | {"action": "reserve", "stop_epoch": state["stop_epoch"]}
        )
        check_current()
        require(
            hosted_review.send("author-write", binding | {"action": "status"}) == state,
            "delivery or Stop epoch changed",
        )
        hosted_review.send("author-write", envelope | {"action": "confirm"})
        review = request(path + "/reviews", token, payload, "POST")
    require(matches(review), "review response does not match the authorized payload")
    accepted = hosted_review.send(
        "author-write", envelope | {"action": "observe", "review_id": review["id"]}
    )
    require(accepted["github_review_id"] == review["id"], "review observation was not recorded")
    print(f"Verified review abstention {review['html_url']}")


def main():
    delivery = os.environ["REVIEW_DELIVERY_ID"]
    require(re.fullmatch(r"[A-Za-z0-9-]{1,100}", delivery), "invalid delivery ID")
    publish(
        {
            "delivery_id": delivery,
            "run_id": f"{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}",
        },
        int(os.environ["REVIEW_PR"]),
        os.environ["REVIEW_HEAD"],
        os.environ["GITHUB_TOKEN"],
        os.environ["GITHUB_REPOSITORY"],
    )


if __name__ == "__main__":
    main()
