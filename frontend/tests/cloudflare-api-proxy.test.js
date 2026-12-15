import test from "node:test";
import assert from "node:assert/strict";
import { onRequest } from "../functions/api/[[path]].js";

test("Cloudflare API proxy forwards nested paths, query strings, auth and request bodies to its configured API", async () => {
  const originalFetch = globalThis.fetch;
  let capturedUrl;
  let capturedInit;
  globalThis.fetch = async (url, init) => {
    capturedUrl = String(url);
    capturedInit = init;
    return Response.json({ ok: true }, { status: 200 });
  };

  try {
    const request = new Request(
      "https://nova-erp.io/api/procurement/companies/company-1/accounts?limit=25&offset=50",
      {
        method: "POST",
        headers: {
          Authorization: "Bearer test-token",
          "Content-Type": "application/json",
          Origin: "https://nova-erp.io",
          Referer: "https://nova-erp.io/dashboard",
        },
        body: JSON.stringify({ marker: "proxy-test" }),
      },
    );
    const response = await onRequest({
      request,
      env: { NOVA_API_ORIGIN: "https://nova-preview-api.example.test" },
    });
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { ok: true });
    assert.equal(
      capturedUrl,
      "https://nova-preview-api.example.test/procurement/companies/company-1/accounts?limit=25&offset=50",
    );
    assert.equal(capturedInit.method, "POST");
    assert.equal(capturedInit.headers.get("authorization"), "Bearer test-token");
    assert.equal(capturedInit.headers.get("content-type"), "application/json");
    assert.equal(capturedInit.headers.has("origin"), false);
    assert.equal(capturedInit.headers.has("referer"), false);
    assert.equal(await new Response(capturedInit.body).text(), JSON.stringify({ marker: "proxy-test" }));
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("Cloudflare API proxy fails closed when no upstream is configured", async () => {
  const request = new Request("https://nova-erp.io/api/health");
  const response = await onRequest({ request, env: {} });
  assert.equal(response.status, 503);
  assert.deepEqual(await response.json(), {
    detail: "NOVA_API_ORIGIN is not configured for this deployment.",
  });
});

test("Cloudflare API proxy rejects non-HTTPS upstreams", async () => {
  const request = new Request("https://nova-erp.io/api/health");
  const response = await onRequest({
    request,
    env: { NOVA_API_ORIGIN: "http://unsafe.example.test" },
  });
  assert.equal(response.status, 500);
});

test("Cloudflare API proxy returns a controlled 502 when the upstream is unreachable", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => {
    throw new Error("simulated upstream network failure");
  };

  try {
    const request = new Request("https://nova-erp.io/api/health");
    const response = await onRequest({
      request,
      env: { NOVA_API_ORIGIN: "https://nova-preview-api.example.test" },
    });
    assert.equal(response.status, 502);
    assert.deepEqual(await response.json(), {
      detail: "NOVA API upstream is temporarily unavailable.",
    });
    assert.equal(response.headers.get("cache-control"), "no-store");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
