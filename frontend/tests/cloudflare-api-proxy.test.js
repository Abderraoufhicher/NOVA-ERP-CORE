import test from "node:test";
import assert from "node:assert/strict";
import { onRequest } from "../functions/api/[[path]].js";

test("production Pages host forwards to the production API", async () => {
  const originalFetch = globalThis.fetch;
  let capturedUrl;
  globalThis.fetch = async (url) => {
    capturedUrl = String(url);
    return Response.json({ ok: true }, { status: 200 });
  };

  try {
    const request = new Request(
      "https://nova-erp-core.pages.dev/api/auth/me?include=company",
    );
    const response = await onRequest({ request, env: {} });
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { ok: true });
    assert.equal(
      capturedUrl,
      "https://nova-api-xpv0.onrender.com/auth/me?include=company",
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("preview Pages host forwards only to its explicitly configured staging API", async () => {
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
      "https://c357981f.nova-erp-core.pages.dev/api/procurement/companies/company-1/accounts?limit=25&offset=50",
      {
        method: "POST",
        headers: {
          Authorization: "Bearer test-token",
          "Content-Type": "application/json",
          Origin: "https://c357981f.nova-erp-core.pages.dev",
          Referer: "https://c357981f.nova-erp-core.pages.dev/dashboard",
        },
        body: JSON.stringify({ marker: "proxy-test" }),
      },
    );
    const response = await onRequest({
      request,
      env: { NOVA_STAGING_API_ORIGIN: "https://nova-erp-staging-api.onrender.com/" },
    });
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { ok: true });
    assert.equal(
      capturedUrl,
      "https://nova-erp-staging-api.onrender.com/procurement/companies/company-1/accounts?limit=25&offset=50",
    );
    assert.equal(capturedInit.method, "POST");
    assert.equal(capturedInit.headers.get("authorization"), "Bearer test-token");
    assert.equal(capturedInit.headers.get("content-type"), "application/json");
    assert.equal(capturedInit.headers.has("origin"), false);
    assert.equal(capturedInit.headers.has("referer"), false);
    assert.equal(
      await new Response(capturedInit.body).text(),
      JSON.stringify({ marker: "proxy-test" }),
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("preview Pages host fails closed when the staging API binding is missing", async () => {
  const originalFetch = globalThis.fetch;
  let fetchCalled = false;
  globalThis.fetch = async () => {
    fetchCalled = true;
    throw new Error("fetch must not be called");
  };

  try {
    const request = new Request("https://feature-preview.nova-erp-core.pages.dev/api/health");
    const response = await onRequest({ request, env: {} });
    assert.equal(response.status, 503);
    assert.deepEqual(await response.json(), {
      detail: "NOVA API is not configured for this deployment environment.",
    });
    assert.equal(response.headers.get("cache-control"), "no-store");
    assert.equal(fetchCalled, false);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("preview Pages host rejects a staging binding that points at production", async () => {
  const originalFetch = globalThis.fetch;
  let fetchCalled = false;
  globalThis.fetch = async () => {
    fetchCalled = true;
    return Response.json({ unexpected: true });
  };

  try {
    const request = new Request("https://feature-preview.nova-erp-core.pages.dev/api/health");
    const response = await onRequest({
      request,
      env: { NOVA_STAGING_API_ORIGIN: "https://nova-api-xpv0.onrender.com" },
    });
    assert.equal(response.status, 503);
    assert.equal(fetchCalled, false);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("Cloudflare API proxy returns a controlled 502 when the production upstream is unreachable", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => {
    throw new Error("simulated upstream network failure");
  };

  try {
    const request = new Request("https://nova-erp-core.pages.dev/api/health");
    const response = await onRequest({ request, env: {} });
    assert.equal(response.status, 502);
    assert.deepEqual(await response.json(), {
      detail: "NOVA API upstream is temporarily unavailable.",
    });
    assert.equal(response.headers.get("cache-control"), "no-store");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
