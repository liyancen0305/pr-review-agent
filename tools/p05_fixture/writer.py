"""One-shot App acceptance writer for the approved P05 fixture branch."""

import base64
import hashlib
import hmac
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = "liyancen0305/pr-review-agent"
BRANCH = "p05-receipt-fixture-head"
BASE_BRANCH = "p05-receipt-fixture-base"
BASE = "b48b68f8591123eb1fec790fb119cbac57152b07"
HEAD = "0032771353fa3a7a3191c4908a429a2c79a09f33"
TREE = "3bef43c4b8fcd62e1ae59ee90b105c5327b111b9"
HEAD_TREE = "973feb25ec0c0b674f21d4e0d237f49b6cf54f39"
PATH = "examples/p05_receipt/subject.py"
SOURCE = "def square(value):\n    return value * value\n"
MESSAGE = "Format P05 receipt fixture"
ACTOR = "pr-review-agent-liyancen[bot]"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else canonical(value)).hexdigest()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify_controller(key):
    receipt = json.loads(Path(__file__).with_name("controller-receipt.json").read_bytes())
    record = receipt["record"]
    signature = hmac.new(key, canonical(record), hashlib.sha256).hexdigest()
    require(
        len(key) == 32 and hmac.compare_digest(signature, receipt["signature"]),
        "controller signature mismatch",
    )
    expected = {
        "repository": REPO,
        "pull_request": 1,
        "head": HEAD,
        "base": BASE,
        "candidate_tree": TREE,
        "payload_hash": digest({PATH: SOURCE}),
        "requirements_digest": digest(["P05 format receipt fixture", "format only"]),
        "observation_source": "protected_runner_format_candidate",
        "control_commit": "b656c3dad08ae08414d67a786fe1fa2d85da76df",
        "run_id": "46199073522",
    }
    require(all(record.get(k) == v for k, v in expected.items()), "controller binding mismatch")
    application = record["application_tests"]
    require(
        application["profile"] == "p05-square-fixture-v1"
        and application["head_tree"] == HEAD_TREE
        and application["candidate_tree"] == TREE
        and application["cases"] == [["negative", -4, 16], ["zero", 0, 0], ["positive", 5, 25]]
        and all(
            application[name]["exit"] == 0
            and application[name]["observed"] == {"negative": 16, "zero": 0, "positive": 25}
            for name in ("head", "candidate")
        ),
        "application evidence mismatch",
    )
    return record


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(path, token, data=None, method=None):
    req = urllib.request.Request(
        "https://api.github.com" + path,
        data=None if data is None else canonical(data),
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method=method,
    )
    with urllib.request.build_opener(NoRedirect).open(req, timeout=20) as resp:
        body = resp.read(1024 * 1024)
        return json.loads(body) if body else None


def installation_token(pem, *, permissions=None):
    def b64(data):
        return base64.urlsafe_b64encode(data).decode().rstrip("=")

    now = int(time.time())
    claims = {"iat": now - 60, "exp": now + 480, "iss": "5970977"}
    unsigned = b64(canonical({"alg": "RS256", "typ": "JWT"})) + "." + b64(canonical(claims))
    with tempfile.NamedTemporaryFile() as keyfile:
        keyfile.write(pem.encode())
        keyfile.flush()
        result = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", keyfile.name],
            input=unsigned.encode(),
            capture_output=True,
            check=True,
            timeout=10,
        )
    jwt = unsigned + "." + b64(result.stdout)
    return request(
        "/app/installations/186949726/access_tokens",
        jwt,
        {
            "repositories": ["pr-review-agent"],
            "permissions": permissions or {"contents": "write", "pull_requests": "read"},
        },
    )["token"]


def remote_state(token, record):
    pr = request(f"/repos/{REPO}/pulls/1", token)
    branch = request(f"/repos/{REPO}/branches/{BRANCH}", token)
    require(
        pr["state"] == "open"
        and pr["head"]["ref"] == BRANCH
        and pr["base"]["ref"] == BASE_BRANCH
        and pr["head"]["repo"]["full_name"] == pr["base"]["repo"]["full_name"] == REPO
        and pr["base"]["sha"] == BASE
        and not branch["protected"]
        and digest([pr["title"], pr["body"] or ""]) == record["requirements_digest"],
        "fixture permission or PR version changed",
    )
    tip = branch["commit"]["sha"]
    require(pr["head"]["sha"] == tip, "PR and ref lookup disagree")
    return tip


def reconcile(token, record):
    tip = remote_state(token, record)
    if tip == HEAD:
        return None
    commit = request(f"/repos/{REPO}/commits/{tip}", token)
    require(
        commit["sha"] == tip
        and commit["commit"]["tree"]["sha"] == TREE
        and [item["sha"] for item in commit["parents"]] == [HEAD]
        and commit["commit"]["message"] == MESSAGE
        and (commit["author"] or {}).get("login") == ACTOR,
        "remote commit did not match the approved App write",
    )
    return commit["html_url"]


def dispatch(token):
    query = """
mutation($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input: $input) { commit { oid } }
}
"""
    payload = {
        "branch": {"repositoryNameWithOwner": REPO, "branchName": BRANCH},
        "expectedHeadOid": HEAD,
        "message": {"headline": MESSAGE},
        "fileChanges": {
            "additions": [{"path": PATH, "contents": base64.b64encode(SOURCE.encode()).decode()}]
        },
        "clientMutationId": "p05-fixture-46199073522",
    }
    # Reconcile independently even if the mutation response is lost or ambiguous.
    try:
        request("/graphql", token, {"query": query, "variables": {"input": payload}})
    except (OSError, ValueError):
        print("Dispatch response unavailable. Reading the remote commit.")


def main():
    operation = os.environ["OPERATION"]
    require(operation in {"dispatch", "reconcile"}, "unsupported writer operation")
    record = verify_controller(bytes.fromhex(os.environ.pop("RUNNER_RECEIPT_KEY")))
    token = installation_token(os.environ.pop("APP_PRIVATE_KEY"))
    try:
        url = reconcile(token, record)
        if url is None and operation == "dispatch":
            print(f"Sending fixture-only conditional write for {HEAD}")
            dispatch(token)
            time.sleep(2)
            url = reconcile(token, record)
        require(url is not None, "Approved App commit remains unobserved")
        print(f"Reconciled App commit: {url}")
    finally:
        try:
            request("/installation/token", token, method="DELETE")
        except OSError:
            print("Installation token revocation unavailable; token will expire")


if __name__ == "__main__":
    main()
