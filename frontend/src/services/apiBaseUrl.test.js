import test from "node:test";
import assert from "node:assert/strict";
import { resolveApiBaseUrl } from "./apiBaseUrl.js";

test("Cloudflare Pages preview and production hosts use the same-origin API proxy", () => {
  assert.equal(resolveApiBaseUrl("fix-preview.nova-erp-core.pages.dev"), "/api");
  assert.equal(resolveApiBaseUrl("nova-erp-core.pages.dev"), "/api");
});

test("NOVA custom apex and www domains use the Cloudflare Pages API proxy", () => {
  assert.equal(resolveApiBaseUrl("nova-erp.io"), "/api");
  assert.equal(resolveApiBaseUrl("www.nova-erp.io"), "/api");
});

test("hostname matching is case-insensitive and ignores a trailing dot", () => {
  assert.equal(resolveApiBaseUrl("WWW.NOVA-ERP.IO."), "/api");
});

test("explicit API origin is preserved for non-Cloudflare deployments", () => {
  assert.equal(
    resolveApiBaseUrl("localhost", { VITE_API_BASE_URL: "https://api.example.test/" }),
    "https://api.example.test",
  );
});

test("self-hosted deployments can keep a relative API origin", () => {
  assert.equal(resolveApiBaseUrl("localhost", { VITE_SELF_HOSTED: "true" }), "");
});

test("ordinary local development defaults to the configured NOVA API", () => {
  assert.equal(
    resolveApiBaseUrl("localhost", {}),
    "https://nova-api-xpv0.onrender.com",
  );
});

test("Cloudflare proxy selection takes precedence over build-time API overrides", () => {
  assert.equal(
    resolveApiBaseUrl("nova-erp.io", { VITE_API_BASE_URL: "https://api.example.test" }),
    "/api",
  );
});
