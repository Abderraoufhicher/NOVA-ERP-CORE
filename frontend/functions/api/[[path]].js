export async function onRequest({ request, env = {} }) {
  const configuredOrigin = env.NOVA_API_ORIGIN;
  if (!configuredOrigin) {
    return Response.json(
      { detail: "NOVA_API_ORIGIN is not configured for this deployment." },
      { status: 503, headers: { "cache-control": "no-store" } },
    );
  }

  let targetOrigin;
  try {
    targetOrigin = new URL(configuredOrigin);
  } catch {
    return Response.json(
      { detail: "NOVA_API_ORIGIN must be a valid absolute URL." },
      { status: 500, headers: { "cache-control": "no-store" } },
    );
  }
  if (targetOrigin.protocol !== "https:") {
    return Response.json(
      { detail: "NOVA_API_ORIGIN must use HTTPS." },
      { status: 500, headers: { "cache-control": "no-store" } },
    );
  }

  const incoming = new URL(request.url);
  const apiPath = incoming.pathname.slice("/api".length) || "/";
  targetOrigin.pathname = apiPath.startsWith("/") ? apiPath : `/${apiPath}`;
  targetOrigin.search = incoming.search;

  const headers = new Headers(request.headers);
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
    const upstream = await fetch(targetOrigin.toString(), init);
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
