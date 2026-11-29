/** Dispatch a delivery ID to the configured GitHub Actions repository. */
export interface GitHubDispatchConfig {
  appId: string;
  installationId: number;
  repositoryId: number;
  repository: string;
  privateKey: string;
}

const encoder = new TextEncoder();
function base64url(bytes: Uint8Array) {
  return btoa(String.fromCharCode(...bytes)).replace(/=/g, "").replace(/\+/g, "-").replace(/\//g, "_");
}

export async function dispatchReview(
  config: GitHubDispatchConfig, delivery: string,
  send: (url: string, init: RequestInit) => Promise<Response>,
) {
  if (!/^\d+$/.test(config.appId) || !Number.isSafeInteger(config.installationId) ||
      config.installationId <= 0 || !Number.isSafeInteger(config.repositoryId) ||
      config.repositoryId <= 0 || !/^[\w.-]+\/[\w.-]+$/.test(config.repository)) return false;
  const pem = config.privateKey.trim().match(/^-----BEGIN PRIVATE KEY-----\s+([\s\S]+?)\s+-----END PRIVATE KEY-----$/);
  if (!pem) {
    console.warn("GitHub dispatch key is missing or invalid");
    return false;
  }
  const key = await crypto.subtle.importKey(
    "pkcs8", Uint8Array.from(atob(pem[1].replace(/\s/g, "")), char => char.charCodeAt(0)),
    {name: "RSASSA-PKCS1-v1_5", hash: "SHA-256"}, false, ["sign"],
  );
  const now = Math.floor(Date.now() / 1000);
  const claims = [
    {alg: "RS256", typ: "JWT"},
    {iat: now - 60, exp: now + 480, iss: config.appId},
  ].map(value => base64url(encoder.encode(JSON.stringify(value)))).join(".");
  const signature = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, encoder.encode(claims));
  const headers = {
    Accept: "application/vnd.github+json",
    "Content-Type": "application/json",
    "User-Agent": "pr-review-agent",
  };
  const tokenResponse = await send(
    `https://api.github.com/app/installations/${config.installationId}/access_tokens`,
    {
      method: "POST", redirect: "manual",
      headers: {...headers, Authorization: `Bearer ${claims}.${base64url(new Uint8Array(signature))}`},
      body: JSON.stringify({repository_ids: [config.repositoryId], permissions: {contents: "write"}}),
    },
  );
  if (tokenResponse.status !== 201) {
    console.warn("GitHub installation token request status", tokenResponse.status);
    return false;
  }
  const {token} = await tokenResponse.json() as {token?: unknown};
  if (typeof token !== "string" || !token) return false;
  const authorization = {...headers, Authorization: `Bearer ${token}`};
  try {
    const response = await send(`https://api.github.com/repos/${config.repository}/dispatches`, {
      method: "POST", redirect: "manual", headers: authorization,
      body: JSON.stringify({
        event_type: "pr-review-delivery",
        client_payload: {delivery_id: delivery},
      }),
    });
    if (response.status !== 204) console.warn("GitHub dispatch status", response.status);
    return response.status === 204;
  } finally {
    await send("https://api.github.com/installation/token", {
      method: "DELETE", redirect: "manual", headers: authorization,
    }).catch(() => undefined);
  }
}
