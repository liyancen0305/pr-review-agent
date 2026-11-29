"""Apply a single, semantics-preserving formatting fix to the public demo fixture."""

import ast
import base64

from tools.hosted_review import run_view_url, send
from tools.p05_fixture.writer import ACTOR, REPO, request, require

PATH = "tests/fixtures/p12_author/demo_format.py"
BEFORE = b"def double(value):\n    return value*2\n"
AFTER = b"def double(value):\n    return value * 2\n"
MESSAGE = "Format the live demo fixture"


def publish_format(record, binding, token, branch):
    source = request(f"/repos/{REPO}/contents/{PATH}?ref={record['head']}", token)
    require(base64.b64decode(source["content"]) == BEFORE, "unexpected format fixture")
    require(ast.dump(ast.parse(BEFORE)) == ast.dump(ast.parse(AFTER)), "format changes semantics")
    state = send("author-write", binding | {"action": "status"})
    require(
        state["head"] == record["head"]
        and state["base"] == record["base"]
        and state["is_current"] == 1
        and not state["stopped"],
        "format scope changed",
    )
    result = request(
        "/graphql",
        token,
        {
            "query": "mutation($input: CreateCommitOnBranchInput!) { "
            "createCommitOnBranch(input: $input) { commit { oid } } }",
            "variables": {
                "input": {
                    "branch": {"repositoryNameWithOwner": REPO, "branchName": branch},
                    "expectedHeadOid": record["head"],
                    "message": {
                        "headline": MESSAGE,
                        "body": f"Run view: {run_view_url(state['snapshot_id'])}",
                    },
                    "fileChanges": {
                        "additions": [{"path": PATH, "contents": base64.b64encode(AFTER).decode()}]
                    },
                }
            },
        },
    )
    oid = result["data"]["createCommitOnBranch"]["commit"]["oid"]
    commit = request(f"/repos/{REPO}/commits/{oid}", token)
    require(
        commit["author"]["login"] == ACTOR
        and [parent["sha"] for parent in commit["parents"]] == [record["head"]]
        and [file["filename"] for file in commit["files"]] == [PATH],
        "format commit mismatch",
    )
    print(f"Verified App formatting commit {commit['html_url']}")
