import test from "node:test";
import assert from "node:assert/strict";
import { resolveApiBaseUrl } from "./apiBaseUrl.js";

const DIRECT = "https://nova-api-xpv0.onrender.com";

test("Cloudflare Pages hosts call the API directly, never the /api proxy", () => {
  assert.equal(resolveApiBaseUrl("nova-erp-core.pages.dev"), DIRECT);
  assert.equal(resolveApiBaseUrl("fix-preview.nova-erp-core.pages.dev"), DIRECT);
  assert.equal(resolveApiBaseUrl("app.nova-erp.io"), DIRECT);
});

test("build-time API origin wins on every host including pages.dev", () => {
  assert.equal(
    resolveApiBaseUrl("nova-erp-core.pages.dev", { VITE_API_BASE_URL: "https://api.example.test/" }),
    "https://api.example.test",
  );
});

test("self-hosted keeps relative origin; localhost defaults direct", () => {
  assert.equal(resolveApiBaseUrl("localhost", { VITE_SELF_HOSTED: "true" }), "");
  assert.equal(resolveApiBaseUrl("localhost", {}), DIRECT);
});
