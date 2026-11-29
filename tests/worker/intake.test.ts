import {test} from "node:test";
import assert from "node:assert/strict";
import {generateKeyPairSync, webcrypto} from "node:crypto";
import {execFileSync} from "node:child_process";
import {mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {consumeReviewQueue, fetchWorker, hash, intake, signature, type Env, type Statement} from "../../src/worker.ts";
Object.defineProperty(globalThis, "crypto", {value: webcrypto});

class SQLiteStatement implements Statement {
  values: unknown[] = [];
  constructor(public sql: string, private db: SQLite) {}
  bind(...values: unknown[]) { this.values = values; return this; }
  async first<T>() { return this.db.execute([this])[0][0] as T ?? null; }
}
class SQLite {
  constructor(public path: string) {
    execFileSync("python3", ["-c", "import sqlite3,sys; sqlite3.connect(sys.argv[1]).executescript(sys.stdin.read())", path],
      {input: ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011", "0012", "0013", "0014", "0015", "0016", "0017"].map(number => readFileSync(`migrations/${number}.sql`, "utf8")).join("\n")});
  }
  prepare(sql: string) { return new SQLiteStatement(sql, this); }
  execute(statements: SQLiteStatement[]) {
    return JSON.parse(execFileSync("python3", ["tests/worker/sqlite_bridge.py", this.path],
      {input: JSON.stringify(statements.map(s => ({sql: s.sql, values: s.values}))), stdio: ["pipe", "pipe", "pipe"]}).toString());
  }
  async batch(statements: SQLiteStatement[]) { return this.execute(statements); }
}
function fixture() {
  return {action: "opened", number: 1, installation: {id: 10}, repository: {id: 20},
    pull_request: {number: 1, title: "Budget validation", body: "Create and update reject negatives.",
      base: {sha: "a".repeat(40), repo: {id: 20}}, head: {sha: "b".repeat(40), repo: {id: 20}}}};
}
for (const [suffix, expected] of [["A", 401], ["B", 403], ["C", 400], ["D", 202], ["E", 202]] as const) {
  test("T18-" + suffix, async () => {
    const dir = mkdtempSync(join(tmpdir(), "variant-"));
    try {
      const DB = new SQLite(join(dir, "state.sqlite"));
      const env = {DB, GITHUB_WEBHOOK_SECRET: "local-test-only", INSTALLATION_REPOSITORIES: '{"10":[20]}'};
      const body: any = fixture();
      if (suffix === "B") body.installation.id = 999;
      if (suffix === "C") delete body.number;
      if (suffix === "D") body.pull_request.body = null;
      if (suffix === "E") body.pull_request.body = "See [contract](docs/contract.md): create and update reject negatives.";
      const response = await send(env, body, "variant-" + suffix, suffix !== "A");
      assert.equal(response.status, expected);
      assert.equal((await DB.prepare("SELECT count(*) AS n FROM outbox").first<any>()).n, expected === 202 ? 1 : 0);
      if (expected === 202) assert.equal((await DB.prepare("SELECT body FROM snapshots").first<any>()).body, body.pull_request.body ?? "");
    } finally { rmSync(dir, {recursive: true, force: true}); }
  });
}
async function send(env: Env, body: any, delivery = "delivery-1", signed = true) {
  const bytes = new TextEncoder().encode(JSON.stringify(body));
  return intake(new Request("https://local/webhook", {method: "POST", body: bytes,
    headers: {"x-github-delivery": delivery, "x-github-event": "pull_request",
      "x-hub-signature-256": signed ? await signature(env.GITHUB_WEBHOOK_SECRET, bytes) : "bad"}}), env);
}
test("T18: signed intake, denied controls and duplicate persist atomically", async () => {
  const dir = mkdtempSync(join(tmpdir(), "intake-"));
  try {
    const DB = new SQLite(join(dir, "state.sqlite"));
    const env = {DB, GITHUB_WEBHOOK_SECRET: "local-test-only", INSTALLATION_REPOSITORIES: '{"10":[20]}'};
    assert.equal((await send(env, fixture(), "invalid", false)).status, 401);
    const unknown = fixture(); unknown.installation.id = 99;
    assert.equal((await send(env, unknown)).status, 403);
    const absent: any = fixture(); delete absent.number;
    assert.equal((await send(env, absent)).status, 400);
    assert.equal((await DB.prepare("SELECT count(*) AS n FROM outbox").first<any>()).n, 0);
    const empty = fixture(); empty.pull_request.body = "";
    const first = await send(env, empty);
    assert.equal(first.status, 202);
    const identity = await first.json() as any;
    const duplicate = await (await send(env, empty)).json() as any;
    assert.equal(identity.snapshot_id, duplicate.snapshot_id);
    assert.equal(duplicate.duplicate, true);
    assert.equal((await DB.prepare("SELECT count(*) AS n FROM outbox").first<any>()).n, 1);
    assert.equal((await send(env, fixture())).status, 409);
    assert.equal((await DB.prepare("SELECT body FROM snapshots").first<any>()).body, "");
  } finally { rmSync(dir, {recursive: true, force: true}); }
});
test("T41/T46: same SHA edited requirement A-B-A remains reconstructable", async () => {
  const dir = mkdtempSync(join(tmpdir(), "versions-"));
  try {
    const DB = new SQLite(join(dir, "state.sqlite"));
    const env = {DB, GITHUB_WEBHOOK_SECRET: "local-test-only", INSTALLATION_REPOSITORIES: '{"10":[20]}'};
    const identities = [];
    for (const [i, text] of ["Monday", "Tuesday", "Monday"].entries()) {
      const event: any = fixture(); event.action = "edited";
      event.changes = {body: {from: i ? "prior" : ""}};
      event.pull_request.body = text;
      const response = await send(env, event, "version-" + i);
      identities.push((await response.json() as any).snapshot_id);
    }
    assert.equal(new Set(identities).size, 3);
    const rows = DB.execute([DB.prepare("SELECT body,coverage_gaps FROM snapshots ORDER BY rowid")])[0];
    assert.deepEqual(rows.map((r: any) => r.body), ["Monday", "Tuesday", "Monday"]);
    assert.ok(rows.every((r: any) => JSON.parse(r.coverage_gaps).includes("git_objects_pending")));
    assert.throws(() => DB.execute([DB.prepare("UPDATE snapshots SET body='tampered'")]));
  } finally { rmSync(dir, {recursive: true, force: true}); }
});

test("read-only run view requires an explicit repository allowlist", async () => {
  const dir = mkdtempSync(join(tmpdir(), "public-run-"));
  try {
    const DB = new SQLite(join(dir, "state.sqlite"));
    const env = {DB, GITHUB_WEBHOOK_SECRET: "local-test-only", INSTALLATION_REPOSITORIES: '{"10":[20]}'};
    const event = fixture();
    event.pull_request.body = "fixture prompt text which must stay private";
    const {snapshot_id} = await (await send(env, event)).json() as {snapshot_id: string};
    const run = "https://local/runs/" + snapshot_id;
    assert.equal((await fetchWorker(new Request(run), env)).status, 404);
    const publicEnv = {...env, PUBLIC_RUN_REPOSITORY_IDS: "[20]"};
    const response = await fetchWorker(new Request(run), publicEnv);
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("cache-control"), "no-store");
    const html = await response.text();
    assert.match(html, /Pull request #1/);
    assert.match(html, /pending/);
    assert.doesNotMatch(html, /fixture prompt text/);
    const privateSnapshot = await (await send(env, event, "another-intake")).json() as {snapshot_id: string};
    const scoped = {...publicEnv, PUBLIC_RUN_SNAPSHOT_IDS: JSON.stringify([snapshot_id])};
    assert.equal((await fetchWorker(new Request("https://local/runs/" + privateSnapshot.snapshot_id), scoped)).status, 404);
    const scopedHtml = await (await fetchWorker(new Request(run), scoped)).text();
    assert.doesNotMatch(scopedHtml, /Other versions/);
    assert.equal((await fetchWorker(new Request(run, {method: "POST"}), publicEnv)).status, 404);
    const root = new Request("https://local/");
    assert.match(await (await fetchWorker(root, env)).text(), /No public runs yet/);
    const index = await (await fetchWorker(root, scoped)).text();
    assert.match(index, new RegExp(snapshot_id));
    assert.doesNotMatch(index, new RegExp(privateSnapshot.snapshot_id));
    assert.doesNotMatch(index, /fixture prompt text/);
    assert.match(index, /PR #1.*pending/);
  } finally { rmSync(dir, {recursive: true, force: true}); }
});

test("only the operator can advance Stop and Resume epochs", async () => {
  const dir = mkdtempSync(join(tmpdir(), "operator-"));
  try {
    const DB = new SQLite(join(dir, "state.sqlite"));
    const env = {DB, GITHUB_WEBHOOK_SECRET: "local-test-only", INSTALLATION_REPOSITORIES: '{"10":[20]}',
      STOP_TOKEN: "fixture-operator"};
    const command = (path: string, token?: string) => fetchWorker(new Request(`https://local/operator/${path}`, {
      method: "POST", headers: token ? {authorization: "Bearer " + token} : {},
    }), env);
    assert.equal((await command("stop")).status, 401);
    assert.equal((await command("stop", "wrong")).status, 401);
    await send(env, fixture(), "before-stop");
    assert.deepEqual(await (await command("stop", env.STOP_TOKEN)).json(), {stopped: true, stop_epoch: 1});
    await send(env, fixture(), "during-stop");
    assert.deepEqual(await (await command("resume", env.STOP_TOKEN)).json(), {stopped: false, stop_epoch: 2});
    await send(env, fixture(), "after-resume");
    assert.deepEqual(DB.execute([DB.prepare("SELECT status FROM outbox ORDER BY rowid")])[0],
      [{status: "cancelled"}, {status: "cancelled"}, {status: "pending"}]);
  } finally { rmSync(dir, {recursive: true, force: true}); }
});

test("signed hosted reservations fence Stop and share the UTC budget across PRs", async t => {
  const dir = mkdtempSync(join(tmpdir(), "provider-attempts-"));
  try {
    const DB = new SQLite(join(dir, "state.sqlite"));
    const env: Env = {DB, GITHUB_WEBHOOK_SECRET: "fixture-hook", INSTALLATION_REPOSITORIES: '{"10":[20]}',
      ACTIONS_REPOSITORY: "owner/repo", ACTIONS_COORDINATOR_SECRET: "fixture-coordinator",
      ACTIONS_INSTALLATION_ID: "10", ACTIONS_REPOSITORY_ID: "20", STOP_TOKEN: "fixture-operator"};
    const transport = t.mock.method(globalThis, "fetch", async () => {
      throw new Error("unexpected dispatch");
    });
    const call = async (path: string, packet: object) => {
      const body = new TextEncoder().encode(JSON.stringify(packet));
      return fetchWorker(new Request("https://local/coordinator/" + path, {method: "POST", body,
        headers: {"x-coordinator-signature": await signature(env.ACTIONS_COORDINATOR_SECRET!, body)}}), env);
    };
    const control = (action: string) => fetchWorker(new Request("https://local/operator/" + action, {
      method: "POST", headers: {authorization: "Bearer " + env.STOP_TOKEN},
    }), env);
    const bindings = [{delivery_id: "ordinary-one", run_id: "123-1"},
      {delivery_id: "ordinary-two", run_id: "124-1"}];
    for (const [index, binding] of bindings.entries()) {
      const event = fixture();
      event.number = event.pull_request.number = 70 + index;
      assert.equal((await send(env, event, binding.delivery_id)).status, 202);
      assert.equal((await call("claim", binding)).status, 200);
    }
    const attempt = (binding: typeof bindings[0]) => ({...binding, request_id: crypto.randomUUID(),
      role: "embed", reserved: 71, daily_cap: 100, payload_digest: "a".repeat(64),
      utc_day: new Date().toISOString().slice(0, 10)});
    const attempts = bindings.map(attempt);
    const replies = await Promise.all(attempts.map(packet => call("provider-attempt", packet)));
    assert.deepEqual(replies.map(reply => reply.status).sort(), [200, 409]);
    const winner = attempts[replies.findIndex(reply => reply.status === 200)];
    assert.equal((await call("provider-attempt", winner)).status, 409);
    assert.equal((await control("stop")).status, 200);
    assert.equal((await call("provider-attempt", {...attempt(bindings[0]), reserved: 1})).status, 409);
    const outcomes: string[] = [];
    const message = {body: {delivery_id: winner.delivery_id},
      ack: () => outcomes.push("ack"), retry: () => outcomes.push("retry")};
    await consumeReviewQueue({messages: [message]}, env);
    assert.equal((await control("resume")).status, 200);
    await DB.prepare("UPDATE hosted_reviews SET lease_until=0 WHERE delivery_id=? RETURNING lease_until")
      .bind(winner.delivery_id).first();
    await consumeReviewQueue({messages: [message]}, env);
    assert.deepEqual(outcomes, ["ack", "ack"]);
    assert.equal(transport.mock.callCount(), 0);
    assert.equal((await call("provider-attempt", {...attempt(bindings[0]), reserved: 1})).status, 409);
    assert.equal((await call("provider-usage", {...winner, run_id: "999-1", metered: 5})).status, 409);
    assert.equal((await call("provider-usage", {...winner, metered: 5})).status, 200);
    assert.equal((await call("provider-usage", {...winner, metered: 5})).status, 200);
    assert.equal((await call("provider-usage", {...winner, metered: 6})).status, 409);
    assert.deepEqual(await DB.prepare("SELECT count(*) AS n,sum(metered) AS metered FROM hosted_provider_attempts").first(),
      {n: 1, metered: 5});
  } finally { rmSync(dir, {recursive: true, force: true}); }
});

test("queue wakeup carries only a durable delivery ID and can be retried", async () => {
  const dir = mkdtempSync(join(tmpdir(), "queue-"));
  try {
    const git = (...args: string[]) => execFileSync("git", ["-C", dir, ...args], {encoding: "utf8"}).trim();
    git("init", "--quiet");
    git("config", "user.email", "fixture@example.invalid");
    git("config", "user.name", "Fixture");
    const path = join(dir, "budget.py");
    writeFileSync(path, "LIMIT = 0\n");
    git("add", "budget.py");
    git("commit", "-qm", "base");
    const body = fixture();
    body.pull_request.base.sha = git("rev-parse", "HEAD");
    writeFileSync(path, "LIMIT = 12\n");
    git("commit", "-qam", "head");
    body.pull_request.head.sha = git("rev-parse", "HEAD");
    writeFileSync(path, "LIMIT = 999\n");
    const DB = new SQLite(join(dir, "state.sqlite"));
    let fail = true;
    const messages: {delivery_id: string}[] = [];
    const env = {DB, GITHUB_WEBHOOK_SECRET: "local-test-only", INSTALLATION_REPOSITORIES: '{"10":[20]}',
      REVIEW_QUEUE: {async send(message: {delivery_id: string}) {
        const row = await DB.prepare("SELECT status FROM outbox WHERE delivery_id=?")
          .bind(message.delivery_id).first<{status: string}>();
        assert.equal(row?.status, "pending");
        if (fail) throw new Error("controlled queue failure");
        messages.push(message);
      }}};
    assert.equal((await send(env, body, "queued")).status, 503);
    fail = false;
    const retry = await send(env, body, "queued");
    assert.equal(retry.status, 200);
    const {snapshot_id} = await retry.json() as {snapshot_id: string};
    assert.deepEqual(messages, [{delivery_id: "queued"}]);
    const coordinate = (...commands: string[]) => JSON.parse(execFileSync("python3", ["-c", [
      "import json, sys",
      "from review_agent.state import State",
      "state = State(sys.argv[1])",
      ...commands,
    ].join("\n"), DB.path, messages[0].delivery_id, dir], {
      encoding: "utf8", env: {...process.env, PYTHONPATH: "src"},
    }));
    const consume = () => coordinate("print(json.dumps(state.consume_outbox(sys.argv[2])))");
    const version = consume();
    assert.equal(version.snapshot_id, snapshot_id);
    assert.equal(version.pr_key, "20/1");
    assert.equal(consume().version_id, version.version_id);
    assert.deepEqual(await DB.prepare("SELECT status, attempts FROM outbox").first(),
      {status: "consumed", attempts: 1});
    const material = coordinate(
      'lease = state.claim("20/1", "local")',
      'print(json.dumps(state.freeze_claimed_snapshot(lease, {20: sys.argv[3]})))',
    );
    assert.equal(material.head, body.pull_request.head.sha);
    assert.equal(material.body, body.pull_request.body);
    assert.equal(material.sources["budget.py"].text, "LIMIT = 12\n");
  } finally { rmSync(dir, {recursive: true, force: true}); }
});

test("queue consumer retries until the bound coordinator durably accepts delivery", async () => {
  const dir = mkdtempSync(join(tmpdir(), "queue-consumer-"));
  try {
    const DB = new SQLite(join(dir, "state.sqlite"));
    const env: Env = {DB, GITHUB_WEBHOOK_SECRET: "local-test-only", INSTALLATION_REPOSITORIES: '{"10":[20]}'};
    const outcomes: string[] = [];
    const message = {body: {delivery_id: "queued", url: "https://untrusted.invalid"},
      ack: () => outcomes.push("ack"), retry: () => outcomes.push("retry")};
    await consumeReviewQueue({messages: [message]}, env);
    let status = 503;
    const received: unknown[] = [];
    env.REVIEW_COORDINATOR = {async fetch(request) {
      assert.equal(request.url, "https://coordinator.internal/dispatch");
      received.push(await request.json());
      return new Response(null, {status});
    }};
    await consumeReviewQueue({messages: [message]}, env);
    status = 204;
    await consumeReviewQueue({messages: [message]}, env);
    await consumeReviewQueue({messages: [{...message, body: {delivery_id: "../invalid"}}]}, env);
    assert.deepEqual(outcomes, ["retry", "retry", "ack", "ack"]);
    assert.deepEqual(received, [{delivery_id: "queued"}, {delivery_id: "queued"}]);
  } finally { rmSync(dir, {recursive: true, force: true}); }
});

test("GitHub dispatch uses the durable outbox and sends only the delivery ID", async t => {
  const dir = mkdtempSync(join(tmpdir(), "github-dispatch-"));
  try {
    const DB = new SQLite(join(dir, "state.sqlite"));
    const {privateKey} = generateKeyPairSync("rsa", {modulusLength: 2048,
      privateKeyEncoding: {type: "pkcs8", format: "pem"},
      publicKeyEncoding: {type: "spki", format: "pem"}});
    const env: Env = {DB, GITHUB_WEBHOOK_SECRET: "local-test-only", INSTALLATION_REPOSITORIES: '{"10":[20]}',
      GITHUB_APP_ID: "30", GITHUB_APP_PRIVATE_KEY: privateKey, ACTIONS_REPOSITORY: "owner/repo",
      ACTIONS_REPOSITORY_ID: "20", ACTIONS_INSTALLATION_ID: "10"};
    assert.equal((await send(env, fixture(), "queued")).status, 202);
    let dispatchDelivery = "queued";
    const transport = t.mock.method(globalThis, "fetch", async (url: string, init: RequestInit) => {
      const captured = await DB.prepare(
        "SELECT body,status FROM hosted_dispatch_egress WHERE url=? AND method=? ORDER BY rowid DESC LIMIT 1",
      ).bind(url, init.method).first();
      assert.deepEqual(captured, {body: init.body ?? null, status: null});
      if (url.endsWith("/access_tokens")) {
        assert.deepEqual(JSON.parse(String(init.body)), {repository_ids: [20], permissions: {contents: "write"}});
        return Response.json({token: "test-ephemeral"}, {status: 201});
      }
      if (url.endsWith("/dispatches")) {
        assert.equal(url, "https://api.github.com/repos/owner/repo/dispatches");
        assert.deepEqual(JSON.parse(String(init.body)), {
          event_type: "pr-review-delivery", client_payload: {delivery_id: dispatchDelivery},
        });
      } else {
        assert.equal(url, "https://api.github.com/installation/token");
        assert.equal(init.method, "DELETE");
      }
      return new Response(null, {status: 204});
    });
    const outcomes: string[] = [];
    const message = {body: {delivery_id: "queued", untrusted: "ignored"},
      ack: () => outcomes.push("ack"), retry: () => outcomes.push("retry")};
    await consumeReviewQueue({messages: [{...message, body: {delivery_id: "missing"}}, message]}, env);
    await consumeReviewQueue({messages: [message]}, env);
    assert.equal((await send(env, fixture(), "fifo-next")).status, 202);
    const next = {...message, body: {delivery_id: "fifo-next"}};
    await consumeReviewQueue({messages: [next]}, env);
    assert.equal(outcomes.at(-1), "retry");
    await DB.prepare("UPDATE outbox SET status='consumed' WHERE delivery_id='queued' RETURNING status").first();
    dispatchDelivery = "fifo-next";
    await consumeReviewQueue({messages: [next]}, env);
    assert.deepEqual(outcomes, ["retry", "ack", "ack", "retry", "ack"]);
    assert.equal(transport.mock.callCount(), 6);
    const captured = DB.execute([DB.prepare("SELECT method,body,status FROM hosted_dispatch_egress ORDER BY rowid")])[0];
    assert.deepEqual(captured.map((entry: {status: number}) => entry.status), [201, 204, 204, 201, 204, 204]);
    assert.ok(!JSON.stringify(captured).includes("test-ephemeral"));
  } finally { rmSync(dir, {recursive: true, force: true}); }
});

test("hosted coordinator claims once and stores a snapshot-bound signed receipt privately", async () => {
  const dir = mkdtempSync(join(tmpdir(), "hosted-coordinator-"));
  try {
    const DB = new SQLite(join(dir, "state.sqlite"));
    const env: Env = {DB, GITHUB_WEBHOOK_SECRET: "fixture-hook", INSTALLATION_REPOSITORIES: '{"10":[20]}',
      ACTIONS_COORDINATOR_SECRET: "fixture-coordinator", ACTIONS_INSTALLATION_ID: "10",
      ACTIONS_REPOSITORY_ID: "20"};
    const queued = await send(env, fixture());
    const {snapshot_id} = await queued.json() as {snapshot_id: string};
    const binding = {delivery_id: "delivery-1", run_id: "123-1"};
    const call = async (path: string, packet: object, valid = true) => {
      const body = new TextEncoder().encode(JSON.stringify(packet));
      return fetchWorker(new Request("https://local/coordinator/" + path, {method: "POST", body,
        headers: {"x-coordinator-signature": await signature(valid ? "fixture-coordinator" : "wrong", body)}}), env);
    };
    assert.equal((await call("claim", binding, false)).status, 401);
    const claim = await call("claim", binding);
    assert.equal(claim.status, 200);
    assert.equal((await claim.json() as {snapshot_id: string}).snapshot_id, snapshot_id);
    assert.equal((await call("claim", {...binding, run_id: "124-1"})).status, 409);
    assert.equal((await call("receipt", {...binding, receipt: {snapshot_id: "foreign"}})).status, 409);
    const receipt = {...binding, receipt: {snapshot_id, result: {status: "partial"}, outbound_manifest: []}};
    assert.equal((await call("receipt", receipt)).status, 200);
    assert.equal((await call("receipt", receipt)).status, 200);
    assert.equal((await call("receipt", {...binding, receipt: {snapshot_id}})).status, 409);
    const source = {delivery_id: "source-review", parent_delivery_id: "delivery-1",
      kind: "linked_issue", source_id: "21", revision: "r1", content: "Untrusted issue text"};
    assert.equal((await call("source", source, false)).status, 401);
    assert.equal((await call("source", source)).status, 403);
    assert.equal((await call("source", {...source, linked_issue_ids: ["21"]})).status, 202);
    assert.equal((await call("source", {...source, linked_issue_ids: ["21"]})).status, 202);
    assert.equal((await call("source", {...source, content: "changed", linked_issue_ids: ["21"]})).status, 409);
    const imported = await call("claim", {delivery_id: "source-review", run_id: "125-1"});
    assert.equal(imported.status, 200);
    const material = await imported.json() as {snapshot_id: string, imported_source: {content: string}};
    assert.equal(material.snapshot_id, snapshot_id);
    assert.equal(material.imported_source.content, source.content);
    assert.equal((await call("source", {...source, delivery_id: "ci-review", kind: "ci_log"})).status, 202);
    assert.equal((await call("source", {...source, delivery_id: "doc-review", kind: "exe"})).status, 400);
    assert.equal((await call("source", {...source, delivery_id: "doc-review", kind: "eml"})).status, 202);
    assert.equal((await call("claim", {delivery_id: "doc-review", run_id: "126-1"})).status, 409);
    DB.execute([DB.prepare("UPDATE hosted_reviews SET lease_until=0 WHERE delivery_id='source-review'")]);
    assert.equal((await call("claim", {delivery_id: "source-review", run_id: "125-1"})).status, 409);
    assert.equal((await call("claim", {delivery_id: "source-review", run_id: "128-1"})).status, 200);
    assert.equal((await call("receipt", {delivery_id: "source-review", run_id: "125-1", receipt: {snapshot_id}})).status, 409);
    assert.equal((await call("receipt", {delivery_id: "source-review", run_id: "128-1", receipt: {snapshot_id}})).status, 200);
    assert.deepEqual(await DB.prepare("SELECT run_id FROM hosted_expired_attempts").first(), {run_id: "125-1"});
    assert.equal((await call("claim", {delivery_id: "ci-review", run_id: "129-1"})).status, 200);
    assert.equal((await call("receipt", {delivery_id: "ci-review", run_id: "129-1", receipt: {snapshot_id}})).status, 200);
    const document = await call("claim", {delivery_id: "doc-review", run_id: "126-1"});
    const doc = await document.json() as {snapshot_id: string, imported_source: {kind: string, content: string}};
    assert.deepEqual([document.status, doc.snapshot_id, doc.imported_source.kind, doc.imported_source.content],
      [200, snapshot_id, "eml", source.content]);
    const latin = await call("source", {...source, delivery_id: "latin-review", kind: "txt",
      encoding: "latin-1", content: "\u00c9"});
    assert.equal(latin.status, 202);
    assert.equal((await latin.json() as {content_digest: string}).content_digest,
      await hash(Uint8Array.of(0xc9)));
    const writer = {delivery_id: "latin-review", run_id: "130-1",
      payload_digest: "a".repeat(64), stop_epoch: 0, action: "reserve"};
    assert.equal((await call("author-write", {...writer, delivery_id: "doc-review"})).status, 409);
    assert.equal((await call("author-write", writer)).status, 200);
    assert.equal((await call("author-write", {...writer, action: "confirm"})).status, 200);
    assert.equal((await call("author-write", writer)).status, 409);
    assert.equal((await call("stop-probe", {...binding, action: "start"})).status, 200);
    const stopPacket = {...binding, action: "finish", start_epoch: 0, stop_epoch: 1,
      cancelled: true, container_absent: true, process_exit: 137};
    assert.equal((await call("stop-probe", stopPacket)).status, 409);
    DB.execute([DB.prepare("UPDATE control SET stopped=1,stop_epoch=1 WHERE singleton=1")]);
    assert.equal((await call("author-write", {...writer, action: "confirm"})).status, 409);
    const authorStatus = await call("author-write", {...writer, action: "status"});
    assert.equal((await authorStatus.json() as {snapshot_id: string}).snapshot_id, snapshot_id);
    const publicEnv = {...env, PUBLIC_RUN_REPOSITORY_IDS: "[20]", PUBLIC_RUN_SNAPSHOT_IDS: "[]"};
    const runPage = () => fetchWorker(new Request("https://local/runs/" + snapshot_id), publicEnv);
    assert.equal((await runPage()).status, 404);
    assert.equal((await call("author-write", {...writer, action: "observe", review_id: 42})).status, 200);
    const publishedPage = await runPage();
    assert.equal(publishedPage.status, 200);
    const publishedHtml = await publishedPage.text();
    assert.doesNotMatch(publishedHtml, /Create and update reject negatives/);
    assert.match(publishedHtml, /<dt>Dispatch<\/dt><dd>cancelled<\/dd>/);
    assert.equal((await call("author-write", {...writer, action: "observe", review_id: 43})).status, 409);
    const poll = await call("stop-probe", {...binding, action: "poll"});
    assert.deepEqual(await poll.json(), {start_epoch: 0, stop_epoch: 1, stopped: 1});
    assert.equal((await call("stop-probe", {...stopPacket, stop_epoch: 2})).status, 409);
    assert.equal((await call("stop-probe", stopPacket)).status, 200);
    assert.equal((await fetchWorker(new Request("https://local/runs/" + snapshot_id), env)).status, 404);
  } finally { rmSync(dir, {recursive: true, force: true}); }
});

test("demo monitoring admits only signed, scoped and minimized updates", async () => {
  const dir = mkdtempSync(join(tmpdir(), "demo-monitor-"));
  try {
    const DB = new SQLite(join(dir, "state.sqlite"));
    const env = {DB, GITHUB_WEBHOOK_SECRET: "local-test-only", INSTALLATION_REPOSITORIES: '{"10":[20]}',
      ACTIONS_COORDINATOR_SECRET: "coordinator-test", ACTIONS_REPOSITORY_ID: "20",
      ACTIONS_INSTALLATION_ID: "10", PUBLIC_RUN_REPOSITORY_IDS: "[20]",
      PUBLIC_RUN_SNAPSHOT_IDS: "[]", DEMO_RUN_PR: "1", STOP_TOKEN: "stop-test"};
    const {snapshot_id} = await (await send(env, fixture())).json() as {snapshot_id: string};
    const call = async (endpoint: string, fields: Record<string, unknown>, signed = true) => {
      const bytes = new TextEncoder().encode(JSON.stringify({delivery_id: "delivery-1", run_id: "123-1", ...fields}));
      return fetchWorker(new Request("https://local/coordinator/" + endpoint, {method: "POST", body: bytes,
        headers: {"x-coordinator-signature": signed ? await signature(env.ACTIONS_COORDINATOR_SECRET, bytes) : "bad"}}), env);
    };
    assert.equal((await (await call("claim", {})).json() as {demo_monitoring: boolean}).demo_monitoring, true);
    const progress = {step: "Reviewing changes", decision: "ask_author",
      calls: [{role: "light", status: "success", neurons: 12.25, content: "private"}]};
    assert.equal((await call("demo-progress", progress, false)).status, 401);
    assert.equal((await call("demo-progress", {...progress, run_id: "998-1"})).status, 409);
    assert.equal((await call("demo-progress", {...progress, decision: "<script>"})).status, 400);
    assert.equal((await call("demo-progress", progress)).status, 200);
    const view = () => fetchWorker(new Request("https://local/runs/" + snapshot_id), env);
    const page = await (await view()).text();
    assert.match(page, /12.25 Neurons/);
    assert.doesNotMatch(page, /private|Create and update/);
    assert.equal((await call("stop-probe", {action: "start"})).status, 200);
    assert.match(await (await view()).text(), /Sandbox active/);
    const stopPath = "/runs/" + snapshot_id + "/stop/123-1";
    assert.match(await (await view()).text(), new RegExp(stopPath));
    const browserStop = (path: string, token?: string) => fetchWorker(new Request("https://local" + path, {
      method: "POST", headers: token ? {authorization: "Bearer " + token} : {},
    }), env);
    assert.equal((await browserStop(stopPath)).status, 401);
    assert.equal((await browserStop(stopPath, "wrong")).status, 401);
    assert.equal((await browserStop(stopPath.replace("123-1", "998-1"), "stop-test")).status, 409);
    await DB.prepare("UPDATE hosted_stop_probes SET expires_at=0 WHERE run_id='123-1' RETURNING run_id").first();
    assert.equal((await browserStop(stopPath, "stop-test")).status, 409);
    const expiredPage = await (await view()).text();
    assert.match(expiredPage, /Sandbox ended without a cancellation receipt/);
    assert.doesNotMatch(expiredPage, /id="stop-run"/);
    await DB.prepare("UPDATE hosted_stop_probes SET expires_at=unixepoch()+85 WHERE run_id='123-1' RETURNING run_id").first();
    assert.equal((await browserStop(stopPath, "stop-test")).status, 200);
    assert.equal((await browserStop(stopPath, "stop-test")).status, 409);
    assert.equal((await call("demo-progress", progress)).status, 409);
    assert.equal((await call("stop-probe", {action: "finish", start_epoch: 0, stop_epoch: 1,
      cancelled: true, container_absent: true, process_exit: 137})).status, 200);
    assert.match(await (await view()).text(), /Cancellation confirmed · container absent · exit 137/);
    assert.deepEqual(await DB.prepare("SELECT stop_epoch,stopped FROM control_history").first(),
      {stop_epoch: 1, stopped: 1});
    const index = await (await fetchWorker(new Request("https://local/"), env)).text();
    assert.match(index, new RegExp(snapshot_id));
    assert.match(index, /PR #1.*cancelled/);
  } finally { rmSync(dir, {recursive: true, force: true}); }
});
