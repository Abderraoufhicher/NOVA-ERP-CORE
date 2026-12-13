const PRODUCTION_API_ORIGIN = "https://nova-api-xpv0.onrender.com";
const DEFAULT_STAGING_API_ORIGIN = "https://nova-erp-staging-api.onrender.com";
const PRODUCTION_HOSTS = new Set([
  "nova-erp-core.pages.dev",
  "app.nova-erp.io",
]);

function resolveUpstreamOrigin(hostname, env) {
  if (PRODUCTION_HOSTS.has(hostname)) {
    return PRODUCTION_API_ORIGIN;
  }

  // Every non-production Pages hostname is preview-only. Never fall back to
  // the production API when a preview binding is missing or misconfigured.
  if (hostname.endsWith(".pages.dev")) {
    const configured = typeof env?.NOVA_STAGING_API_ORIGIN === "string"
      && env.NOVA_STAGING_API_ORIGIN.trim()
      ? env.NOVA_STAGING_API_ORIGIN.trim()
      : DEFAULT_STAGING_API_ORIGIN;
    if (!configured) return null;

    try {
      const parsed = new URL(configured);
      if (
        parsed.protocol !== "https:" ||
        parsed.username ||
        parsed.password ||
        parsed.search ||
        parsed.hash ||
        parsed.origin === PRODUCTION_API_ORIGIN
      ) {
        return null;
      }
      return parsed.origin;
    } catch {
      return null;
    }
  }

  return null;
}

export async function onRequest({ request, env }) {
  const incoming = new URL(request.url);
  const upstreamOrigin = resolveUpstreamOrigin(incoming.hostname.toLowerCase(), env);

  if (!upstreamOrigin) {
    return Response.json(
      { detail: "NOVA API is not configured for this deployment environment." },
      { status: 503, headers: { "cache-control": "no-store" } },
    );
  }

  const apiPath = incoming.pathname.slice("/api".length) || "/";
  const target = new URL(upstreamOrigin);
  target.pathname = apiPath.startsWith("/") ? apiPath : `/${apiPath}`;
  target.search = incoming.search;

  const headers = new Headers(request.headers);
  // This is a server-to-server request; browser-origin CORS checks are not relevant.
  headers.delete("host");
  headers.delete("origin");
  headers.delete("referer");
  headers.delete("content-length");

  const init = {
    method: request.method,
    headers,
    redirect: "manual",
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = request.body;
  }

  try {
    const upstream = await fetch(target.toString(), init);
    const responseHeaders = new Headers(upstream.headers);
    responseHeaders.delete("content-length");
    responseHeaders.delete("content-encoding");
    responseHeaders.delete("transfer-encoding");
    responseHeaders.set("cache-control", "no-store");

    return new Response(upstream.body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers: responseHeaders,
    });
  } catch {
    return Response.json(
      { detail: "NOVA API upstream is temporarily unavailable." },
      { status: 502, headers: { "cache-control": "no-store" } },
    );
  }
}
