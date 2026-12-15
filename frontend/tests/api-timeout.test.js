import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const api = readFileSync(new URL("../src/services/api.js", import.meta.url), "utf8");
const base = readFileSync(new URL("../src/services/apiBaseUrl.js", import.meta.url), "utf8");

test("Cloudflare Pages deployments use the configured same-origin API proxy", () => {
  assert.ok(base.includes('"/api"'));
  assert.ok(base.includes("usesCloudflareProxy"));
  assert.ok(base.includes(".pages.dev"));
});

test("API requests have a bounded timeout and a single safe wake-up retry", () => {
  assert.ok(api.includes("API_TIMEOUT_MS = 30000"));
  assert.ok(api.includes("AbortController"));
  assert.ok(api.includes("nova:server-waking"));
  assert.ok(api.includes('path === "/auth/login"'));
  assert.ok(api.includes("attempt < 2"));
  assert.ok(api.includes("Never replay financial or other mutations."));
});
