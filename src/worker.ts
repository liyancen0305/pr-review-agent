/** Authenticated intake only. No model or writer credentials belong in this component. */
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
}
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
  if (old) return old.payload_digest === payloadDigest ? json({snapshot_id: old.snapshot_id, duplicate: true})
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
    if (raced?.payload_digest === payloadDigest) return json({snapshot_id: raced.snapshot_id, duplicate: true});
    return json({error: "durable intake unavailable"}, 503);
  }
  return json({snapshot_id: snapshotId, outbox_id: "dispatch:" + delivery}, 202);
}
export default { fetch: intake };
