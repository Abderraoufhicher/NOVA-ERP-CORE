const DEFAULT_API_ORIGIN = "https://nova-api-xpv0.onrender.com";

// Static hosting (Cloudflare Pages / GitHub Pages / any static host) must
// call the API origin DIRECTLY. The previous same-origin proxy Pages
// Function proxy consumed Cloudflare Workers quota on every ERP request;
// when the quota was exhausted login failed before reaching the API.
// VITE_API_BASE_URL (build time) always wins; VITE_SELF_HOSTED=true keeps
// a relative origin for single-host deployments behind one reverse proxy.
export function resolveApiBaseUrl(hostname, env = {}) {
  void hostname; // Host no longer changes routing: no proxy on any host.
  const baseUrl =
    env.VITE_API_BASE_URL ??
    (env.VITE_SELF_HOSTED === "true" ? "" : DEFAULT_API_ORIGIN);
  let normalized = String(baseUrl);
  while (normalized.endsWith("/")) normalized = normalized.slice(0, -1);
  return normalized;
}
