/** Authenticated intake and an explicitly enabled, read-only run view. */
import {demoBrowserScript, demoBrowserStyle, demoFixture, saveDemoPhase, saveDemoProgress} from "./demo_view";
import {dispatchReview} from "./github_dispatch";

export interface Statement {
  bind(...values: unknown[]): Statement;
  first<T>(): Promise<T | null>;
}
export interface Database {
  prepare(sql: string): Statement;
  batch(statements: Statement[]): Promise<unknown>;
}
export interface Env {
  DB: Database;
  GITHUB_WEBHOOK_SECRET: string;
  // JSON object mapping authorized installation IDs to repository IDs.
  INSTALLATION_REPOSITORIES: string;
  PUBLIC_RUN_REPOSITORY_IDS?: string;
  PUBLIC_RUN_SNAPSHOT_IDS?: string;
  STOP_TOKEN?: string;
  DEMO_RUN_PR?: string;
  REVIEW_QUEUE?: {send(message: {delivery_id: string}): Promise<void>};
  REVIEW_COORDINATOR?: {fetch(request: Request): Promise<Response>};
  GITHUB_APP_ID?: string;
  GITHUB_APP_PRIVATE_KEY?: string;
  ACTIONS_REPOSITORY?: string;
  ACTIONS_REPOSITORY_ID?: string;
  ACTIONS_INSTALLATION_ID?: string;
  ACTIONS_COORDINATOR_SECRET?: string;
}
type ReviewQueueMessage = {body: unknown; ack(): void; retry(): void};
const FIFO_READY = "NOT EXISTS(SELECT 1 FROM outbox older JOIN deliveries prior " +
  "ON prior.delivery_id=older.delivery_id WHERE older.rowid<o.rowid AND older.status='pending' " +
  "AND prior.repository_id=d.repository_id AND prior.pr=d.pr)";
const encoder = new TextEncoder();
const json = (body: unknown, status = 200) => Response.json(body, {status});
const object = (value: unknown): value is Record<string, any> =>
  value !== null && typeof value === "object" && !Array.isArray(value);
const id = (value: unknown): value is number => Number.isSafeInteger(value) && Number(value) > 0;
const sha = (value: unknown): value is string =>
  typeof value === "string" && /^[a-f0-9]{40}$/.test(value);
export async function hash(bytes: Uint8Array): Promise<string> {
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)))
    .map(x => x.toString(16).padStart(2, "0")).join("");
}
export async function signature(secret: string, bytes: Uint8Array): Promise<string> {
  const key = await crypto.subtle.importKey("raw", encoder.encode(secret),
    {name: "HMAC", hash: "SHA-256"}, false, ["sign"]);
  return "sha256=" + Array.from(new Uint8Array(await crypto.subtle.sign("HMAC", key, bytes)))
    .map(x => x.toString(16).padStart(2, "0")).join("");
}
async function authentic(secret: string, value: string | null, bytes: Uint8Array) {
  if (!secret || !value || !/^sha256=[a-f0-9]{64}$/.test(value)) return false;
  const key = await crypto.subtle.importKey("raw", encoder.encode(secret),
    {name: "HMAC", hash: "SHA-256"}, false, ["verify"]);
  const sig = Uint8Array.from(value.slice(7).match(/../g)!, x => parseInt(x, 16));
  return crypto.subtle.verify("HMAC", key, sig, bytes);
}
async function boundedBody(request: Request, maximum: number) {
  if (Number(request.headers.get("content-length")) > maximum) throw new Error("size");
  const reader = request.body?.getReader();
  if (!reader) return new Uint8Array();
  const chunks: Uint8Array[] = [];
  let length = 0;
  while (true) {
    const {value, done} = await reader.read();
    if (done) break;
    length += value.length;
    if (length > maximum) { await reader.cancel(); throw new Error("size"); }
    chunks.push(value);
  }
  const bytes = new Uint8Array(length);
  let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
  return bytes;
}
async function wakeOutbox(env: Env, delivery: string, body: unknown, status: number) {
  if (env.REVIEW_QUEUE) {
    try {
      const outbox = await env.DB.prepare("SELECT status FROM outbox WHERE delivery_id=?")
        .bind(delivery).first<{status: string}>();
      if (outbox?.status === "pending") await env.REVIEW_QUEUE.send({delivery_id: delivery});
    } catch {
      return json({error: "intake persisted; queue wakeup pending"}, 503);
    }
  }
  return json(body, status);
}

export async function intake(request: Request, env: Env): Promise<Response> {
  if (request.method !== "POST" || new URL(request.url).pathname !== "/webhook")
    return json({error: "not found"}, 404);
  let bytes: Uint8Array;
  try { bytes = await boundedBody(request, 1024 * 1024); }
  catch { return json({error: "payload too large"}, 413); }
  if (!await authentic(env.GITHUB_WEBHOOK_SECRET, request.headers.get("x-hub-signature-256"), bytes))
    return json({error: "invalid signature"}, 401);
  const delivery = request.headers.get("x-github-delivery");
  if (!delivery || !/^[A-Za-z0-9-]{1,100}$/.test(delivery)) return json({error: "delivery ID"}, 400);
  if (request.headers.get("x-github-event") !== "pull_request") return json({ignored: true}, 202);
  let body: any;
  try { body = JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(bytes)); }
  catch { return json({error: "invalid JSON"}, 400); }
  if (!object(body) || !object(body.installation) || !object(body.repository) ||
      !object(body.pull_request) || !id(body.installation.id) || !id(body.repository.id) ||
      !id(body.number)) return json({error: "required identifiers"}, 400);
  const pr = body.pull_request;
  if (!id(pr.number) || pr.number !== body.number || !object(pr.base) || !object(pr.head) ||
      !sha(pr.base.sha) || !sha(pr.head.sha) || typeof pr.title !== "string" ||
      pr.title.length > 1024 || !(pr.body === null || typeof pr.body === "string") ||
      (pr.body?.length ?? 0) > 65536 || !object(pr.base.repo) ||
      pr.base.repo.id !== body.repository.id || !object(pr.head.repo) || !id(pr.head.repo.id))
    return json({error: "invalid PR fields"}, 400);
  let authorized: Record<string, number[]>;
  try { authorized = JSON.parse(env.INSTALLATION_REPOSITORIES); }
  catch { return json({error: "authorization unavailable"}, 503); }
  if (!Array.isArray(authorized[String(body.installation.id)]) ||
      !authorized[String(body.installation.id)].includes(body.repository.id))
    return json({error: "unauthorized repository or installation"}, 403);
  if (!["opened", "reopened", "synchronize", "edited"].includes(body.action))
    return json({ignored: true}, 202);
  if (body.action === "edited" && (!object(body.changes) ||
      !["title", "body", "base"].some(key => key in body.changes))) return json({ignored: true}, 202);
  const payloadDigest = await hash(bytes);
  const old = await env.DB.prepare("SELECT snapshot_id, payload_digest FROM deliveries WHERE delivery_id = ?")
    .bind(delivery).first<{snapshot_id: string, payload_digest: string}>();
  if (old) return old.payload_digest === payloadDigest ? wakeOutbox(env, delivery, {snapshot_id: old.snapshot_id, duplicate: true}, 200)
    : json({error: "delivery content collision"}, 409);
  const requirementDigest = await hash(encoder.encode(JSON.stringify([pr.title, pr.body ?? ""])));
  // Delivery identity preserves A -> B -> A even when requirements and head repeat.
  const snapshotId = await hash(encoder.encode(JSON.stringify([
    delivery, body.repository.id, body.number, pr.base.sha, pr.head.sha, requirementDigest])));
  try {
    await env.DB.batch([
      env.DB.prepare("INSERT INTO snapshots(snapshot_id,repository_id,pr,base,head,requirement_digest,title,body) VALUES(?,?,?,?,?,?,?,?)")
        .bind(snapshotId, body.repository.id, body.number, pr.base.sha, pr.head.sha,
          requirementDigest, pr.title, pr.body ?? ""),
      env.DB.prepare("INSERT INTO deliveries VALUES(?,?,?,?,?,?,?,?)")
        .bind(delivery, body.installation.id, body.repository.id, body.number, payloadDigest,
          snapshotId, new Date().toISOString(), new TextDecoder().decode(bytes)),
      env.DB.prepare("INSERT INTO outbox(outbox_id,delivery_id) VALUES(?,?)")
        .bind("dispatch:" + delivery, delivery),
    ]);
  } catch {
    const raced = await env.DB.prepare("SELECT snapshot_id, payload_digest FROM deliveries WHERE delivery_id = ?")
      .bind(delivery).first<{snapshot_id: string, payload_digest: string}>();
    if (raced?.payload_digest === payloadDigest) return wakeOutbox(env, delivery, {snapshot_id: raced.snapshot_id, duplicate: true}, 200);
    return json({error: "durable intake unavailable"}, 503);
  }
  return wakeOutbox(env, delivery, {snapshot_id: snapshotId, outbox_id: "dispatch:" + delivery}, 202);
}
type IntakeSummary = {
  repository_id: number;
  pr: number;
  head: string;
  base: string;
  received_at: string;
  dispatch_status: string;
  run_id: string | null;
  state: string | null;
  used_neurons: number | null;
  pending_requests: number;
  completed_requests: number;
  history: string;
};

const escapeHtml = (value: unknown) => String(value).replace(/[&<>"']/g, character => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[character]!));

function page(title: string, body: string, live = false): Response {
  return new Response(
    `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${title}</title>${live ? '<link rel="stylesheet" href="/demo-monitor.css">' : ""}</head><body><main>${body}</main>${live ? '<script src="/demo-monitor.js" defer></script>' : ""}</body></html>`,
    {headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
      "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'" +
        (live ? "; script-src 'self'; style-src 'self'; connect-src 'self'" : ""),
      "X-Content-Type-Options": "nosniff",
    }},
  );
}

async function controlRequest(request: Request, env: Env, stopped: boolean,
    probe?: {snapshot: string, run: string}): Promise<Response> {
  if (request.method !== "POST") return json({error: "not found"}, 404);
  const authorization = request.headers.get("authorization");
  if (!env.STOP_TOKEN || !authorization) return json({error: "unauthorized"}, 401);
  const [provided, expected] = await Promise.all([
    hash(encoder.encode(authorization)), hash(encoder.encode("Bearer " + env.STOP_TOKEN)),
  ]);
  let mismatch = 0;
  for (let i = 0; i < expected.length; i++) mismatch |= provided.charCodeAt(i) ^ expected.charCodeAt(i);
  if (mismatch) return json({error: "unauthorized"}, 401);
  if (probe) {
    const next = await env.DB.prepare(
      "UPDATE control SET stopped=1,stop_epoch=stop_epoch+1 WHERE singleton=1 AND stopped=0 " +
      "AND EXISTS(SELECT 1 FROM hosted_stop_probes p JOIN deliveries d USING(delivery_id) " +
      "WHERE p.run_id=? AND d.snapshot_id=? AND d.repository_id=? AND d.pr=? " +
      "AND p.start_epoch=control.stop_epoch AND p.expires_at>unixepoch() AND p.receipt IS NULL) RETURNING stop_epoch",
    ).bind(probe.run, probe.snapshot, Number(env.ACTIONS_REPOSITORY_ID), Number(env.DEMO_RUN_PR))
      .first<{stop_epoch: number}>();
    return next ? json({stopped: true, stop_epoch: next.stop_epoch}) : json({error: "sandbox no longer active"}, 409);
  }
  const next = await env.DB.prepare(
    "UPDATE control SET stopped=?,stop_epoch=stop_epoch+(stopped<>?) " +
    "WHERE singleton=1 RETURNING stopped,stop_epoch",
  ).bind(stopped ? 1 : 0, stopped ? 1 : 0).first<{stopped: number, stop_epoch: number}>();
  return next ? json({stopped: Boolean(next.stopped), stop_epoch: next.stop_epoch})
    : json({error: "control unavailable"}, 503);
}

export async function fetchWorker(request: Request, env: Env): Promise<Response> {
  const {pathname} = new URL(request.url);
  if (pathname === "/webhook") return intake(request, env);
  if (pathname === "/operator/stop") return controlRequest(request, env, true);
  if (pathname === "/operator/resume") return controlRequest(request, env, false);
  const browserStop = /^\/runs\/([a-f0-9]{64})\/stop\/(\d{1,20}-\d{1,10})$/.exec(pathname);
  if (browserStop && env.DEMO_RUN_PR)
    return controlRequest(request, env, true, {snapshot: browserStop[1], run: browserStop[2]});
  if (pathname === "/coordinator/claim" || pathname === "/coordinator/receipt" ||
      pathname === "/coordinator/source" || pathname === "/coordinator/stop-probe" ||
      pathname === "/coordinator/author-write" || pathname === "/coordinator/demo-progress" ||
      pathname === "/coordinator/demo-phase" || pathname === "/coordinator/provider-attempt" ||
      pathname === "/coordinator/provider-usage")
    return coordinatorRequest(request, env, pathname);
  if (request.method !== "GET") return json({error: "not found"}, 404);
  if (pathname === "/demo-monitor.js" && env.DEMO_RUN_PR)
    return new Response(demoBrowserScript, {headers: {
      "Content-Type": "text/javascript; charset=utf-8", "X-Content-Type-Options": "nosniff",
    }});
  if (pathname === "/demo-monitor.css" && env.DEMO_RUN_PR)
    return new Response(demoBrowserStyle, {headers: {
      "Content-Type": "text/css; charset=utf-8", "X-Content-Type-Options": "nosniff",
    }});
  if (pathname === "/") return recentRuns(env);
  const match = /^\/runs\/([a-f0-9]{64})$/.exec(pathname);
  if (!match) return json({error: "not found"}, 404);

  let publicRepositories: unknown;
  let publicSnapshots: unknown;
  try {
    publicRepositories = JSON.parse(env.PUBLIC_RUN_REPOSITORY_IDS ?? "[]");
    publicSnapshots = env.PUBLIC_RUN_SNAPSHOT_IDS === undefined
      ? null : JSON.parse(env.PUBLIC_RUN_SNAPSHOT_IDS);
  }
  catch { return json({error: "not found"}, 404); }
  if (!Array.isArray(publicRepositories) || !publicRepositories.length) return json({error: "not found"}, 404);
  if (publicSnapshots !== null && (!Array.isArray(publicSnapshots) || !publicSnapshots.includes(match[1]))) {
    const visible = await env.DB.prepare(
      "SELECT s.repository_id,s.pr,EXISTS(SELECT 1 FROM deliveries d " +
      "JOIN hosted_author_writes w USING(delivery_id) WHERE d.snapshot_id=s.snapshot_id " +
      "AND w.github_review_id IS NOT NULL) AS published FROM snapshots s WHERE s.snapshot_id=?",
    ).bind(match[1]).first<{repository_id: number, pr: number, published: number}>();
    if (!visible || !publicRepositories.includes(visible.repository_id) ||
        (!visible.published && !demoFixture(env, visible.repository_id, visible.pr)))
      return json({error: "not found"}, 404);
  }
  const summary = await env.DB.prepare(
    "SELECT s.repository_id,s.pr,s.head,s.base,d.received_at,o.status AS dispatch_status," +
    "coalesce(v.run_id,h.run_id) AS run_id,coalesce(v.state,json_extract(h.receipt,'$.receipt.result.status')) AS state," +
    "CASE WHEN v.run_id IS NOT NULL THEN (SELECT sum(actual) FROM requests WHERE run_id=v.run_id) " +
    "ELSE (SELECT CASE WHEN count(*)=count(metered) THEN sum(metered) END " +
    "FROM hosted_provider_attempts a WHERE a.delivery_id=d.delivery_id AND a.run_id=h.run_id) END AS used_neurons," +
    "(SELECT count(*) FROM requests WHERE run_id=v.run_id AND status IN ('intent','sent','unknown')) AS pending_requests," +
    "(SELECT count(*) FROM requests WHERE run_id=v.run_id AND status NOT IN ('intent','sent','unknown')) AS completed_requests," +
    "(SELECT json_group_array(snapshot_id) FROM (SELECT snapshot_id FROM deliveries " +
    "WHERE repository_id=s.repository_id AND pr=s.pr ORDER BY received_at DESC,rowid DESC LIMIT 10)) AS history " +
    "FROM snapshots s JOIN deliveries d ON d.snapshot_id=s.snapshot_id " +
    "JOIN outbox o ON o.delivery_id=d.delivery_id LEFT JOIN versions v ON v.snapshot_id=s.snapshot_id " +
    "LEFT JOIN hosted_reviews h ON h.delivery_id=d.delivery_id " +
    "WHERE s.snapshot_id=? ORDER BY d.rowid DESC,v.version_no DESC LIMIT 1",
  ).bind(match[1]).first<IntakeSummary>();
  if (!summary || !publicRepositories.includes(summary.repository_id)) return json({error: "not found"}, 404);

  if (demoFixture(env, summary.repository_id, summary.pr))
    return demoRunPage(env, summary, match[1]);

  const fields = [
    ["Version", match[1]], ["Head", summary.head], ["Base", summary.base],
    ["Received", summary.received_at], ["Dispatch", summary.dispatch_status],
    ...(summary.run_id ? [
      ["Run", summary.run_id], ["Step", summary.state ?? "Pending"],
      ["Waiting requests", summary.pending_requests], ["Completed requests", summary.completed_requests],
      ["Recorded Neurons", summary.used_neurons ?? "Unmeasured"],
    ] : []),
  ].map(([label, value]) => `<dt>${label}</dt><dd>${escapeHtml(value)}</dd>`).join("");
  const links = (JSON.parse(summary.history) as string[])
    .filter(version => /^[a-f0-9]{64}$/.test(version) && version !== match[1])
    .filter(version => publicSnapshots === null || (Array.isArray(publicSnapshots) && publicSnapshots.includes(version)))
    .map(version => `<li><a href="/runs/${version}">${version}</a></li>`).join("");
  const history = links ? `<h2>Other versions</h2><ul>${links}</ul>` : "";
  return page("Review intake", `<h1>Pull request #${escapeHtml(summary.pr)}</h1><dl>${fields}</dl>${history}`);
}

async function recentRuns(env: Env) {
  const empty = () => page("PR Review Agent", "<h1>PR Review Agent</h1><p>No public runs yet.</p>");
  let repositories: unknown;
  let snapshots: unknown;
  try {
    repositories = JSON.parse(env.PUBLIC_RUN_REPOSITORY_IDS ?? "[]");
    snapshots = JSON.parse(env.PUBLIC_RUN_SNAPSHOT_IDS ?? "null");
  } catch { return empty(); }
  if (!Array.isArray(repositories) || !repositories.length ||
      (snapshots !== null && !Array.isArray(snapshots))) return empty();
  const result = await env.DB.prepare(
    "SELECT coalesce(json_group_array(json_object('snapshot',snapshot,'repository',repository," +
    "'pr',pr,'status',status)),'[]') AS runs FROM (" +
    "SELECT s.snapshot_id AS snapshot,d.repository_id AS repository,d.pr," +
    "CASE WHEN o.status='cancelled' THEN 'cancelled' ELSE " +
    "coalesce(json_extract(h.receipt,'$.receipt.result.status')," +
    "CASE WHEN h.lease_until>unixepoch() THEN 'running' ELSE o.status END) END AS status " +
    "FROM deliveries d JOIN snapshots s USING(snapshot_id) JOIN outbox o USING(delivery_id) " +
    "LEFT JOIN hosted_reviews h USING(delivery_id) " +
    "WHERE d.repository_id IN (SELECT value FROM json_each(?)) " +
    "AND (? OR d.snapshot_id IN (SELECT value FROM json_each(?)) OR (d.repository_id=? AND d.pr=?) " +
    "OR EXISTS(SELECT 1 FROM hosted_author_writes w JOIN deliveries observed USING(delivery_id) " +
    "WHERE observed.snapshot_id=d.snapshot_id AND w.github_review_id IS NOT NULL)) " +
    "AND d.rowid=(SELECT max(same.rowid) FROM deliveries same WHERE same.snapshot_id=d.snapshot_id) " +
    "ORDER BY d.rowid DESC LIMIT 20)",
  ).bind(JSON.stringify(repositories), snapshots === null ? 1 : 0, JSON.stringify(snapshots ?? []),
    Number(env.ACTIONS_REPOSITORY_ID) || 0, Number(env.DEMO_RUN_PR) || 0)
    .first<{runs: string}>();
  const rows = JSON.parse(result?.runs ?? "[]") as {
    snapshot: string, repository: number, pr: number, status: string,
  }[];
  if (!rows.length) return empty();
  const items = rows.map(row => {
    const repo = row.repository === Number(env.ACTIONS_REPOSITORY_ID) && env.ACTIONS_REPOSITORY
      ? env.ACTIONS_REPOSITORY : "Repository " + row.repository;
    return `<li><a href="/runs/${escapeHtml(row.snapshot)}">${escapeHtml(repo)} · PR #${row.pr}</a> · ${escapeHtml(row.status)}</li>`;
  }).join("");
  return page("PR Review Agent", `<h1>PR Review Agent</h1><h2>Recent runs</h2><ul>${items}</ul>`);
}

async function demoRunPage(env: Env, summary: IntakeSummary, snapshot: string) {
  const progress = summary.run_id ? await env.DB.prepare(
    "SELECT progress FROM demo_run_progress WHERE run_id=?",
  ).bind(summary.run_id).first<{progress: string}>() : null;
  const current = progress && JSON.parse(progress.progress) as {
    step: string, calls: {role: string, status: string, neurons: number | null}[], decision?: string,
    workflow?: {phase: "protected_verification" | "author_delivery" | "published", actions_run: string},
  };
  const probe = await env.DB.prepare(
    "SELECT p.run_id,p.start_epoch,c.stop_epoch,c.stopped,p.expires_at>unixepoch() AS live,json_extract(p.receipt,'$.process_exit') AS exit, " +
    "json_extract(p.receipt,'$.stop_epoch') AS cancellation_epoch " +
    "FROM hosted_stop_probes p JOIN deliveries d USING(delivery_id) JOIN control c ON c.singleton=1 " +
    "WHERE d.snapshot_id=? ORDER BY p.rowid DESC LIMIT 1",
  ).bind(snapshot).first<{run_id: string, start_epoch: number, stop_epoch: number, stopped: number, live: number, exit: number | null, cancellation_epoch: number | null}>();
  const calls = current ? current.calls.map(call =>
    `<li>${escapeHtml(call.role)} · ${escapeHtml(call.status)} · ${call.neurons === null ? "unmeasured" : call.neurons.toFixed(2) + " Neurons"}</li>`).join("") : "";
  const metered = current ? current.calls.flatMap(call => call.neurons === null ? [] : [call.neurons]) : [];
  const phase = current?.workflow;
  const step = phase ? {
    protected_verification: "Protected sandbox verifying findings",
    author_delivery: "GitHub App delivering review and fix",
    published: "Review and formatting fix published",
  }[phase.phase] : summary.state ?? (summary.dispatch_status === "consumed" ? "Review receipt accepted" :
    current?.step ?? "Waiting for coordinator");
  const actionsRepo = phase?.phase === "protected_verification" ? "pr-review-control" : "pr-review-agent";
  const actions = phase ? `<p><a href="https://github.com/liyancen0305/${actionsRepo}/actions/runs/${phase.actions_run}">Actions run ${phase.actions_run}</a></p>` : "";
  const audit = probe ? `<section><h2>Stop audit</h2><p>Run ${escapeHtml(probe.run_id)}</p><p>${
    probe.exit !== null ? `Cancellation confirmed · container absent · exit ${probe.exit} · Stop epoch ${probe.cancellation_epoch}` :
      !probe.live || (!probe.stopped && probe.start_epoch !== probe.stop_epoch) ? "Sandbox ended without a cancellation receipt" :
        probe.stopped ? `Stop epoch ${probe.stop_epoch} · waiting for cancellation receipt` :
          `Sandbox active · start epoch ${probe.start_epoch}`}</p>${
    probe.exit === null && probe.live && !probe.stopped && probe.start_epoch === probe.stop_epoch ? `<button id="stop-run" data-stop="/runs/${snapshot}/stop/${escapeHtml(probe.run_id)}">Stop</button><p id="operator-status" role="status"></p>` : ""}</section>` : "";
  return page("Live review", `<h1>Live review · PR #${summary.pr}</h1>
    <p>Run ${escapeHtml(summary.run_id ?? "pending")} · head ${escapeHtml(summary.head.slice(0, 12))}</p>
    <h2>${escapeHtml(step)}</h2>${actions}<p>Decision ${escapeHtml(current?.decision ?? "pending")}</p>
    <p>Recorded cost ${metered.length ? metered.reduce((a, b) => a + b, 0).toFixed(2) + " Neurons" : "unmeasured"}
    · ${metered.length}/${current?.calls.length ?? 0} metered calls</p><h2>Tool calls</h2><ol>${calls}</ol>${audit}`, true);
}

async function coordinatorRequest(request: Request, env: Env, pathname: string) {
  if (request.method !== "POST" || !env.ACTIONS_COORDINATOR_SECRET)
    return json({error: "not found"}, 404);
  let bytes: Uint8Array;
  try { bytes = await boundedBody(request, 512 * 1024); }
  catch { return json({error: "payload too large"}, 413); }
  const receiptSignature = request.headers.get("x-coordinator-signature");
  if (!await authentic(env.ACTIONS_COORDINATOR_SECRET, receiptSignature, bytes))
    return json({error: "unauthorized"}, 401);
  let data: unknown;
  try { data = JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(bytes)); }
  catch { return json({error: "invalid JSON"}, 400); }
  if (!object(data) || typeof data.delivery_id !== "string" || !/^[A-Za-z0-9-]{1,100}$/.test(data.delivery_id))
    return json({error: "invalid delivery"}, 400);
  const installation = Number(env.ACTIONS_INSTALLATION_ID);
  const repository = Number(env.ACTIONS_REPOSITORY_ID);
  if (!id(installation) || !id(repository)) return json({error: "coordinator unavailable"}, 503);
  if (pathname.endsWith("/source")) return importHostedSource(env, data, installation, repository);
  if (typeof data.run_id !== "string" || !/^\d{1,20}-\d{1,10}$/.test(data.run_id))
    return json({error: "invalid run"}, 400);
  const delivery = data.delivery_id;
  const run = data.run_id;
  if (pathname.endsWith("/provider-usage")) {
    const {request_id, metered} = data;
    if (typeof request_id !== "string" || typeof metered !== "number" ||
        !Number.isFinite(metered) || metered < 0)
      return json({error: "invalid provider usage"}, 400);
    const recorded = await env.DB.prepare(
      "UPDATE hosted_provider_attempts SET metered=? WHERE request_id=? AND delivery_id=? AND run_id=? " +
      "AND (metered IS NULL OR metered=?) AND EXISTS(SELECT 1 FROM deliveries d WHERE d.delivery_id=? " +
      "AND d.installation_id=? AND d.repository_id=?) RETURNING metered",
    ).bind(metered, request_id, delivery, run, metered, delivery, installation, repository).first();
    return recorded ? json(recorded) : json({error: "provider usage not bound to attempt"}, 409);
  }
  if (pathname.endsWith("/provider-attempt")) {
    const {request_id, role, payload_digest, reserved, utc_day, daily_cap} = data;
    if (typeof request_id !== "string" || !/^[a-f0-9-]{36}$/.test(request_id) ||
        typeof role !== "string" || !["embed", "light", "deep"].includes(role) ||
        typeof payload_digest !== "string" || !/^[a-f0-9]{64}$/.test(payload_digest) ||
        typeof reserved !== "number" || !Number.isSafeInteger(reserved) || reserved < 1 || reserved > 500 ||
        typeof daily_cap !== "number" || !Number.isSafeInteger(daily_cap) || daily_cap < 1 || daily_cap > 8000 ||
        typeof utc_day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(utc_day))
      return json({error: "invalid provider reservation"}, 400);
    const permit = await env.DB.prepare(
      "INSERT INTO hosted_provider_attempts(request_id,delivery_id,run_id,stop_epoch,utc_day,role,payload_digest,reserved) " +
      "SELECT ?,d.delivery_id,h.run_id,h.stop_epoch,date('now'),?,?,? " +
      "FROM hosted_reviews h JOIN deliveries d USING(delivery_id) JOIN outbox o USING(delivery_id) " +
      "JOIN control c ON c.singleton=1 WHERE d.delivery_id=? AND h.run_id=? " +
      "AND d.installation_id=? AND d.repository_id=? AND o.status='pending' " +
      "AND h.receipt IS NULL AND h.lease_until>unixepoch() AND c.stopped=0 AND c.stop_epoch=h.stop_epoch " +
      "AND date('now')=? " +
      "AND (SELECT coalesce(sum(max(reserved,coalesce(metered,0))),0) FROM hosted_provider_attempts WHERE run_id=h.run_id)+?<=500 " +
      "AND (SELECT coalesce(sum(max(reserved,coalesce(metered,0))),0) FROM hosted_provider_attempts WHERE utc_day=date('now')) " +
      "+(SELECT coalesce(sum(coalesce(actual,reserved)),0) FROM requests WHERE utc_day=date('now'))+?<=? " +
      "ON CONFLICT(request_id) DO NOTHING RETURNING request_id,stop_epoch",
    ).bind(request_id, role, payload_digest, reserved, delivery, run, installation, repository,
      utc_day, reserved, reserved, daily_cap).first();
    return permit ? json(permit) : json({error: "provider dispatch not authorized"}, 409);
  }
  if (pathname.endsWith("/demo-phase"))
    return saveDemoPhase(env, data, run, delivery, repository, installation);
  if (pathname.endsWith("/demo-progress"))
    return saveDemoProgress(env, data, run, delivery, repository, installation);
  if (pathname.endsWith("/author-write")) {
    const latest = "NOT EXISTS(SELECT 1 FROM deliveries newer WHERE newer.repository_id=d.repository_id " +
      "AND newer.pr=d.pr AND newer.rowid>d.rowid)";
    if (data.action === "status") {
      const status = await env.DB.prepare(
        "SELECT d.pr,s.snapshot_id,s.head,s.base,s.title,s.body,c.stopped,c.stop_epoch," + latest + " AS is_current " +
        "FROM deliveries d JOIN snapshots s USING(snapshot_id) JOIN control c ON c.singleton=1 " +
        "WHERE d.delivery_id=? AND d.installation_id=? AND d.repository_id=?",
      ).bind(delivery, installation, repository).first();
      return status ? Response.json(status, {headers: {"Cache-Control": "no-store"}})
        : json({error: "unknown author delivery"}, 404);
    }
    if (typeof data.payload_digest !== "string" || !/^[a-f0-9]{64}$/.test(data.payload_digest))
      return json({error: "invalid author payload digest"}, 400);
    if (data.action === "reserve") {
      const permit = await env.DB.prepare(
        "INSERT INTO hosted_author_writes(delivery_id,payload_digest,writer_run_id,stop_epoch) " +
        "SELECT d.delivery_id,?,?,c.stop_epoch FROM deliveries d JOIN control c ON c.singleton=1 " +
        "WHERE d.delivery_id=? AND d.installation_id=? AND d.repository_id=? AND c.stopped=0 " +
        "AND c.stop_epoch=? AND " + latest + " ON CONFLICT(delivery_id) DO NOTHING RETURNING stop_epoch",
      ).bind(data.payload_digest, run, delivery, installation, repository, data.stop_epoch).first();
      return permit ? json(permit) : json({error: "author write not authorized"}, 409);
    }
    if (data.action === "confirm") {
      const permit = await env.DB.prepare(
        "SELECT w.stop_epoch FROM hosted_author_writes w JOIN deliveries d USING(delivery_id) " +
        "JOIN control c ON c.singleton=1 WHERE w.delivery_id=? AND w.payload_digest=? " +
        "AND w.writer_run_id=? AND w.github_review_id IS NULL AND c.stopped=0 " +
        "AND c.stop_epoch=w.stop_epoch AND " + latest,
      ).bind(delivery, data.payload_digest, run).first();
      return permit ? json(permit) : json({error: "author write no longer authorized"}, 409);
    }
    if (data.action === "observe" && typeof data.review_id === "number" && id(data.review_id)) {
      const observed = await env.DB.prepare(
        "UPDATE hosted_author_writes SET github_review_id=? WHERE delivery_id=? AND payload_digest=? " +
        "AND (github_review_id IS NULL OR github_review_id=?) RETURNING writer_run_id,stop_epoch,github_review_id",
      ).bind(data.review_id, delivery, data.payload_digest, data.review_id).first();
      return observed ? json(observed) : json({error: "unbound author observation"}, 409);
    }
    return json({error: "invalid author write action"}, 400);
  }
  if (pathname.endsWith("/stop-probe")) {
    if (data.action === "start") {
      const accepted = await env.DB.prepare(
        "INSERT INTO hosted_stop_probes(run_id,delivery_id,start_epoch,expires_at) " +
        "SELECT ?,d.delivery_id,c.stop_epoch,unixepoch()+85 FROM deliveries d JOIN control c ON c.singleton=1 " +
        "WHERE d.delivery_id=? AND d.installation_id=? AND d.repository_id=? AND c.stopped=0 " +
        "ON CONFLICT(run_id) DO NOTHING RETURNING start_epoch",
      ).bind(run, delivery, installation, repository).first();
      return accepted ? json(accepted) : json({error: "probe cannot start"}, 409);
    }
    if (data.action === "poll") {
      const state = await env.DB.prepare(
        "SELECT p.start_epoch,c.stop_epoch,c.stopped FROM hosted_stop_probes p " +
        "JOIN control c ON c.singleton=1 WHERE p.run_id=? AND p.delivery_id=?",
      ).bind(run, delivery).first();
      return state ? json(state) : json({error: "unknown probe"}, 404);
    }
    if (data.action === "finish" && data.cancelled === true && data.container_absent === true &&
        typeof data.start_epoch === "number" && Number.isSafeInteger(data.start_epoch) &&
        typeof data.stop_epoch === "number" && Number.isSafeInteger(data.stop_epoch) &&
        typeof data.process_exit === "number" && Number.isInteger(data.process_exit) &&
        data.process_exit !== 0) {
      const checksum = await hash(bytes);
      const result = await env.DB.prepare(
        "UPDATE hosted_stop_probes SET receipt=?,receipt_digest=?,receipt_signature=? " +
        "WHERE run_id=? AND delivery_id=? AND start_epoch=? AND (receipt_digest IS NULL OR receipt_digest=?) " +
        "AND EXISTS(SELECT 1 FROM control c WHERE c.singleton=1 AND c.stopped=1 AND c.stop_epoch=? AND c.stop_epoch>start_epoch) " +
        "RETURNING receipt_digest",
      ).bind(new TextDecoder().decode(bytes), checksum, receiptSignature, run, delivery,
        data.start_epoch, checksum, data.stop_epoch).first();
      return result ? json(result) : json({error: "cancellation not accepted"}, 409);
    }
    return json({error: "invalid probe action"}, 400);
  }
  if (pathname.endsWith("/claim")) {
    const claim = await env.DB.prepare(
      "INSERT INTO hosted_reviews(delivery_id,run_id,stop_epoch,lease_until) " +
      "SELECT d.delivery_id,?,c.stop_epoch,unixepoch()+600 FROM deliveries d JOIN outbox o USING(delivery_id) " +
      "JOIN control c ON c.singleton=1 WHERE d.delivery_id=? AND d.installation_id=? " +
      "AND d.repository_id=? AND o.status='pending' AND c.stopped=0 " +
      "AND " + FIFO_READY + " " +
      "AND NOT EXISTS(SELECT 1 FROM hosted_expired_attempts WHERE run_id=?) " +
      "ON CONFLICT(delivery_id) DO UPDATE SET run_id=excluded.run_id,stop_epoch=excluded.stop_epoch," +
      "lease_until=excluded.lease_until WHERE hosted_reviews.receipt IS NULL " +
      "AND hosted_reviews.run_id<>excluded.run_id " +
      "AND coalesce(hosted_reviews.lease_until,0)<=unixepoch() RETURNING run_id",
    ).bind(run, delivery, installation, repository, run).first<{run_id: string}>();
    if (!claim) return json({error: "delivery not claimable"}, 409);
    const snapshot = await env.DB.prepare(
      "SELECT s.snapshot_id,s.repository_id,s.pr,s.base,s.head,s.title,s.body " +
      "FROM snapshots s JOIN deliveries d USING(snapshot_id) WHERE d.delivery_id=?",
    ).bind(delivery).first<Record<string, unknown>>();
    const columns = "kind,source_id,revision,content_digest,content";
    const source = await env.DB.prepare(
      `SELECT ${columns},'utf-8' AS encoding FROM hosted_sources WHERE delivery_id=? UNION ALL ` +
      `SELECT ${columns},encoding FROM hosted_material WHERE delivery_id=?`,
    ).bind(delivery, delivery).first();
    const monitoring = snapshot && demoFixture(env, repository, Number(snapshot.pr))
      ? {demo_monitoring: true} : {};
    return Response.json({...snapshot, ...monitoring, ...(source ? {imported_source: source} : {})},
      {headers: {"Cache-Control": "no-store"}});
  }
  if (!object(data.receipt) || typeof data.receipt.snapshot_id !== "string")
    return json({error: "invalid receipt"}, 400);
  const receipt = new TextDecoder().decode(bytes);
  const digest = await hash(bytes);
  const updated = await env.DB.prepare(
    "UPDATE hosted_reviews SET receipt=?,receipt_digest=?,receipt_signature=?,receipt_url=? WHERE delivery_id=? AND run_id=? " +
    "AND (receipt_digest IS NULL OR receipt_digest=?) " +
    "AND (receipt_digest IS NOT NULL OR lease_until>unixepoch()) " +
    "AND stop_epoch=(SELECT stop_epoch FROM control WHERE singleton=1 AND stopped=0) " +
    "AND EXISTS(SELECT 1 FROM deliveries WHERE delivery_id=? AND snapshot_id=?) RETURNING receipt_digest",
  ).bind(receipt, digest, receiptSignature, request.url, delivery, run, digest, delivery, data.receipt.snapshot_id).first();
  if (!updated) return json({error: "receipt not accepted"}, 409);
  if (env.REVIEW_QUEUE) {
    try {
      const next = await env.DB.prepare(
        "SELECT d.delivery_id FROM deliveries finished JOIN deliveries d " +
        "ON d.repository_id=finished.repository_id AND d.pr=finished.pr " +
        "JOIN outbox o ON o.delivery_id=d.delivery_id JOIN control c ON c.singleton=1 " +
        "WHERE finished.delivery_id=? AND o.status='pending' AND c.stopped=0 " +
        "AND " + FIFO_READY + " ORDER BY o.rowid LIMIT 1",
      ).bind(delivery).first<{delivery_id: string}>();
      if (next) await env.REVIEW_QUEUE.send({delivery_id: next.delivery_id});
    } catch {
      // The selected delivery remains in the durable outbox.
      console.warn("Review receipt stored; next queue wakeup pending");
    }
  }
  return json(updated);
}

async function importHostedSource(env: Env, data: Record<string, unknown>, installation: number, repository: number) {
  const {delivery_id: delivery, parent_delivery_id: parent, kind, source_id: source,
    revision, content, linked_issue_ids: linked} = data;
  const sourceId = /^[A-Za-z0-9_-]{1,120}$/;
  const document = typeof kind === "string" && DOCUMENT_FORMATS.has(kind);
  const encoding = data.encoding ?? "utf-8";
  if (typeof parent !== "string" || !/^[A-Za-z0-9-]{1,100}$/.test(parent) ||
      (!document && kind !== "ci_log" && kind !== "linked_issue") || typeof source !== "string" ||
      !sourceId.test(source) || typeof revision !== "string" || !sourceId.test(revision) ||
      typeof content !== "string" || (encoding !== "utf-8" &&
        (!document || encoding !== "latin-1" || /[^\u0000-\u00ff]/.test(content)))) {
    return json({error: "invalid source envelope"}, 400);
  }
  const sourceBytes = encoding === "latin-1"
    ? Uint8Array.from(content, character => character.charCodeAt(0)) : encoder.encode(content);
  if (sourceBytes.length > 128 * 1024) return json({error: "source too large"}, 400);
  if (kind === "linked_issue" && (!Array.isArray(linked) || !linked.includes(source))) {
    return json({error: "issue lacks a trusted link grant"}, 403);
  }
  const parentRow = await env.DB.prepare(
    "SELECT d.pr,d.snapshot_id,d.payload FROM deliveries d JOIN control c ON c.singleton=1 " +
    "WHERE d.delivery_id=? AND d.installation_id=? AND d.repository_id=? AND c.stopped=0",
  ).bind(parent, installation, repository).first<{pr: number, snapshot_id: string, payload: string}>();
  if (!parentRow) return json({error: "source outside intake scope"}, 403);
  const contentDigest = await hash(sourceBytes);
  const envelopeDigest = await hash(encoder.encode(JSON.stringify([parent, kind, source, revision, contentDigest])));
  const table = document ? "hosted_material" : "hosted_sources";
  try {
    await env.DB.batch([
      env.DB.prepare("INSERT INTO deliveries SELECT ?,?,?,?,?,?,?,? " +
        "WHERE EXISTS(SELECT 1 FROM control WHERE singleton=1 AND stopped=0)")
        .bind(delivery, installation, repository, parentRow.pr, envelopeDigest, parentRow.snapshot_id,
          new Date().toISOString(), parentRow.payload),
      env.DB.prepare(`INSERT INTO ${table} VALUES(?,?,?,?,?,?,?${document ? ",?" : ""})`)
        .bind(delivery, parent, kind, source, revision, contentDigest, content,
          ...(document ? [encoding] : [])),
      env.DB.prepare("INSERT INTO outbox(outbox_id,delivery_id) VALUES(?,?)")
        .bind("dispatch:" + delivery, delivery),
    ]);
  } catch {
    const existing = await env.DB.prepare(
      `SELECT d.payload_digest FROM deliveries d JOIN ${table} s USING(delivery_id) WHERE delivery_id=?`,
    ).bind(delivery).first<{payload_digest: string}>();
    if (existing?.payload_digest !== envelopeDigest) return json({error: "source collision or unavailable"}, 409);
  }
  return wakeOutbox(env, String(delivery), {delivery_id: delivery, content_digest: contentDigest}, 202);
}

const DOCUMENT_FORMATS = new Set(["eml", "html", "csv", "txt", "json", "md"]);

export async function consumeReviewQueue(batch: {messages: ReviewQueueMessage[]}, env: Env) {
  for (const message of batch.messages) {
    const body = message.body;
    if (!object(body) || typeof body.delivery_id !== "string" ||
        !/^[A-Za-z0-9-]{1,100}$/.test(body.delivery_id)) {
      message.ack();
      continue;
    }
    try {
      if (env.ACTIONS_REPOSITORY) {
        const installationId = Number(env.ACTIONS_INSTALLATION_ID);
        const repositoryId = Number(env.ACTIONS_REPOSITORY_ID);
        const allowed = await env.DB.prepare(
          "SELECT o.status," + FIFO_READY + " AS ready,coalesce(h.lease_until,0)>unixepoch() AS active," +
          "o.dispatch_until>unixepoch() AS dispatching,c.stopped " +
          "FROM outbox o JOIN deliveries d ON d.delivery_id=o.delivery_id " +
          "LEFT JOIN hosted_reviews h ON h.delivery_id=d.delivery_id " +
          "JOIN control c ON c.singleton=1 WHERE o.delivery_id=? " +
          "AND d.installation_id=? AND d.repository_id=?",
        ).bind(body.delivery_id, installationId, repositoryId)
          .first<{status: string, ready: number, active: number, dispatching: number, stopped: number}>();
        if (allowed?.status === "consumed" || allowed?.status === "revoked" || allowed?.status === "cancelled" ||
            allowed?.active === 1 || allowed?.dispatching === 1) {
          message.ack();
          continue;
        }
        if (allowed?.status !== "pending" || allowed.ready !== 1 || allowed.stopped !== 0) {
          message.retry();
          continue;
        }
        const reserved = await env.DB.prepare(
          "UPDATE outbox SET dispatch_until=unixepoch()+60 WHERE delivery_id=? AND status='pending' " +
          "AND dispatch_until<=unixepoch() " +
          "AND EXISTS(SELECT 1 FROM control WHERE singleton=1 AND stopped=0) RETURNING dispatch_until",
        ).bind(body.delivery_id).first();
        if (!reserved) {
          message.retry();
          continue;
        }
        if (await dispatchReview({
          appId: env.GITHUB_APP_ID ?? "",
          installationId, repositoryId, repository: env.ACTIONS_REPOSITORY,
          privateKey: env.GITHUB_APP_PRIVATE_KEY ?? "",
        }, body.delivery_id, async (url, init) => {
          const ref = "github-" + crypto.randomUUID();
          await env.DB.prepare(
            "INSERT INTO hosted_dispatch_egress(ref,delivery_id,url,method,body) VALUES(?,?,?,?,?) RETURNING ref",
          ).bind(ref, body.delivery_id, url, init.method, init.body ?? null).first();
          const response = await fetch(url, init);
          await env.DB.prepare(
            "UPDATE hosted_dispatch_egress SET status=? WHERE ref=? RETURNING ref",
          ).bind(response.status, ref).first();
          return response;
        })) {
          message.ack();
        } else {
          message.retry();
        }
        continue;
      }
      const response = await env.REVIEW_COORDINATOR?.fetch(new Request(
        "https://coordinator.internal/dispatch",
        {method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({delivery_id: body.delivery_id})},
      ));
      // The coordinator returns 204 only after accepting durable responsibility.
      if (response?.status === 204) message.ack();
      else message.retry();
    } catch (error) {
      console.warn("Review queue handler failed", error instanceof Error ? error.name : "unknown");
      message.retry();
    }
  }
}

export async function redriveHostedQueue(env: Env) {
  if (!env.REVIEW_QUEUE || !env.ACTIONS_REPOSITORY) return;
  const next = await env.DB.prepare(
    "SELECT d.delivery_id FROM outbox o JOIN deliveries d USING(delivery_id) " +
    "LEFT JOIN hosted_reviews h USING(delivery_id) JOIN control c ON c.singleton=1 " +
    "WHERE o.status='pending' AND c.stopped=0 AND d.installation_id=? AND d.repository_id=? " +
    "AND coalesce(h.lease_until,0)<=unixepoch() AND o.dispatch_until<=unixepoch() " +
    "AND " + FIFO_READY + " ORDER BY o.rowid LIMIT 1",
  ).bind(Number(env.ACTIONS_INSTALLATION_ID), Number(env.ACTIONS_REPOSITORY_ID))
    .first<{delivery_id: string}>();
  if (next) await env.REVIEW_QUEUE.send({delivery_id: next.delivery_id});
}

export default { fetch: fetchWorker, queue: consumeReviewQueue,
  scheduled: (_event: unknown, env: Env) => redriveHostedQueue(env) };
