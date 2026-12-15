import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const api = readFileSync(new URL("../src/services/api.js", import.meta.url), "utf8");
const base = readFileSync(new URL("../src/services/apiBaseUrl.js", import.meta.url), "utf8");

test("no Pages Function proxy routing remains", () => {
  assert.ok(!base.includes('"/api"'));
  assert.ok(!base.includes("usesCloudflareProxy"));
});

test("requests have a 30s timeout and one wake-up retry", () => {
  assert.ok(api.includes("API_TIMEOUT_MS = 30000"));
  assert.ok(api.includes("AbortController"));
  assert.ok(api.includes("nova:server-waking"));
  assert.ok(api.includes("/auth/login"));
});
