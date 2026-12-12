const API_ORIGIN = "https://nova-api-xpv0.onrender.com";

export async function onRequest({ request }) {
  const incoming = new URL(request.url);
  const apiPath = incoming.pathname.slice("/api".length) || "/";
  const target = new URL(API_ORIGIN);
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
