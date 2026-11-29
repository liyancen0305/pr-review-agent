import type {Env} from "./worker";

export function demoFixture(env: Env, repository: number, pr: number) {
  return Boolean(env.DEMO_RUN_PR && Number(env.DEMO_RUN_PR) === pr &&
    Number(env.ACTIONS_REPOSITORY_ID) === repository);
}

export const demoSteps = ["Inspecting frozen PR", "Reviewing changes", "Receipt prepared"];
export const demoRoles = ["embed", "light", "deep"];
export const demoStates = ["started", "success", "invalid", "timeout", "dispatch_denied"];
export const demoDecisions = ["ask_author", "investigate", "confirmed_conflict", "resolved", "review_complete"];

export async function saveDemoProgress(env: Env, data: Record<string, unknown>, run: string,
    delivery: string, repository: number, installation: number) {
  if (!env.DEMO_RUN_PR) return Response.json({}, {status: 404});
  const {step, calls, decision} = data;
  if (typeof step !== "string" || !demoSteps.includes(step) ||
      (decision !== undefined && (typeof decision !== "string" || !demoDecisions.includes(decision))) ||
      !Array.isArray(calls) || calls.length > 12) return Response.json({}, {status: 400});
  const safeCalls = [];
  for (const call of calls) {
    if (!call || !demoRoles.includes(call.role) || !demoStates.includes(call.status) ||
        (call.neurons !== null && (typeof call.neurons !== "number" ||
          !Number.isFinite(call.neurons) || call.neurons < 0))) return Response.json({}, {status: 400});
    safeCalls.push({role: call.role, status: call.status, neurons: call.neurons});
  }
  const row = await env.DB.prepare(
    "INSERT INTO demo_run_progress(run_id,progress) " +
    "SELECT h.run_id,? FROM hosted_reviews h JOIN deliveries d USING(delivery_id) " +
    "JOIN control c ON c.singleton=1 WHERE h.run_id=? AND h.delivery_id=? AND d.repository_id=? " +
    "AND d.installation_id=? AND d.pr=? AND h.receipt IS NULL AND c.stopped=0 AND h.stop_epoch=c.stop_epoch " +
    "ON CONFLICT(run_id) DO UPDATE SET progress=excluded.progress RETURNING run_id",
  ).bind(JSON.stringify({step, calls: safeCalls, decision}), run, delivery, repository,
    installation, Number(env.DEMO_RUN_PR)).first();
  return row ? Response.json({accepted: true}) : Response.json({}, {status: 409});
}


export async function saveDemoPhase(env: Env, data: Record<string, unknown>, run: string,
    delivery: string, repository: number, installation: number) {
  if (!env.DEMO_RUN_PR) return Response.json({}, {status: 404});
  const {phase, actions_run} = data;
  if ((phase !== "protected_verification" && phase !== "author_delivery" && phase !== "published") ||
      typeof actions_run !== "string" || !/^\d{1,20}$/.test(actions_run))
    return Response.json({}, {status: 400});
  const state = JSON.stringify({phase, actions_run});
  const row = await env.DB.prepare(
    "INSERT INTO demo_run_progress(run_id,progress) " +
    "SELECT h.run_id,json_set('{\"calls\":[]}','$.workflow',json(?)) FROM hosted_reviews h " +
    "JOIN deliveries d USING(delivery_id) WHERE h.run_id=? AND h.delivery_id=? AND d.repository_id=? " +
    "AND d.installation_id=? AND d.pr=? AND h.receipt_digest IS NOT NULL " +
    "ON CONFLICT(run_id) DO UPDATE SET progress=json_set(progress,'$.workflow',json(?)) RETURNING run_id",
  ).bind(state, run, delivery, repository, installation, Number(env.DEMO_RUN_PR), state).first();
  return row ? Response.json({accepted: true}) : Response.json({}, {status: 409});
}

export const demoBrowserScript = `
  const refresh = async () => {
    try {
      const response = await fetch(location.pathname, {cache: "no-store"});
      if (!response.ok) return;
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      document.querySelector("main").replaceChildren(...page.querySelector("main").childNodes);
      const status = document.querySelector("#operator-status");
      if (status && result) status.textContent = result;
    } catch {
      // Keep the last observed state if a refresh fails.
    } finally {
      setTimeout(refresh, 1000);
    }
  };
  const dialog = document.createElement("dialog");
  dialog.innerHTML = '<form method="dialog"><p>Stop the demo sandbox and cancel pending reviews.</p><label>Operator token <input name="token" type="password" required autocomplete="off"></label> <button value="stop">Confirm Stop</button> <button value="cancel" formnovalidate>Cancel</button></form>';
  document.body.append(dialog);
  const input = dialog.querySelector("input");
  let endpoint;
  let result;
  document.addEventListener("click", event => {
    if (event.target.id !== "stop-run" || dialog.open) return;
    endpoint = event.target.dataset.stop;
    dialog.returnValue = "";
    input.value = "";
    dialog.showModal();
  });
  dialog.addEventListener("close", async () => {
    const token = input.value;
    input.value = "";
    if (dialog.returnValue !== "stop" || !token || !endpoint) return;
    try {
      const response = await fetch(endpoint, {
        method: "POST", headers: {authorization: "Bearer " + token},
      });
      result = response.ok ? "Stop requested" : "Stop denied or sandbox no longer active";
    } catch {
      result = "Stop request failed";
    }
    const status = document.querySelector("#operator-status");
    if (status) status.textContent = result;
  });
  setTimeout(refresh, 1000);
`;

export const demoBrowserStyle = `
  :root {color-scheme: light; font-family: system-ui, sans-serif; color: #17263a; background: #f1f5f9}
  main {box-sizing: border-box; max-width: 65rem; margin: 3rem auto; padding: 2.25rem 3rem;
    background: white; border: 1px solid #d6e0ec; border-radius: .75rem}
  h1 {margin: 0; font-size: 2.5rem; letter-spacing: -.035em}
  h2 {font-size: 1.4rem; margin: 1.5rem 0 .45rem}
  p, li {font-size: 1.15rem; margin-block: .5rem; line-height: 1.45}
  ol {padding-left: 1.6rem}
  section {border-top: 1px solid #d6e0ec; margin-top: 1.8rem; padding-top: .3rem}
  button {font: inherit; font-weight: 700; padding: .55rem 1.35rem; color: white; background: #a51f34;
    border: 0; border-radius: .35rem; cursor: pointer}
`;
