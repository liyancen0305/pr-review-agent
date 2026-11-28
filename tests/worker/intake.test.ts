import {test} from "node:test";
import assert from "node:assert/strict";
import {webcrypto} from "node:crypto";
import {execFileSync} from "node:child_process";
import {mkdtempSync, readFileSync, rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {fetchWorker, intake, signature, type Env, type Statement} from "../../src/worker.ts";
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
      {input: ["0001", "0002", "0003", "0004"].map(number => readFileSync(`migrations/${number}.sql`, "utf8")).join("\n")});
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
    assert.equal((await fetchWorker(new Request(run, {method: "POST"}), publicEnv)).status, 404);
    assert.equal((await fetchWorker(new Request("https://local/"), env)).status, 200);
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

test("queue wakeup carries only a durable delivery ID and can be retried", async () => {
  const dir = mkdtempSync(join(tmpdir(), "queue-"));
  try {
    const DB = new SQLite(join(dir, "state.sqlite"));
    let fail = true;
    const messages: unknown[] = [];
    const env = {DB, GITHUB_WEBHOOK_SECRET: "local-test-only", INSTALLATION_REPOSITORIES: '{"10":[20]}',
      REVIEW_QUEUE: {async send(message: {delivery_id: string}) {
        const row = await DB.prepare("SELECT status FROM outbox WHERE delivery_id=?")
          .bind(message.delivery_id).first<{status: string}>();
        assert.equal(row?.status, "pending");
        if (fail) throw new Error("controlled queue failure");
        messages.push(message);
      }}};
    assert.equal((await send(env, fixture(), "queued")).status, 503);
    fail = false;
    assert.equal((await send(env, fixture(), "queued")).status, 200);
    assert.deepEqual(messages, [{delivery_id: "queued"}]);
  } finally { rmSync(dir, {recursive: true, force: true}); }
});
