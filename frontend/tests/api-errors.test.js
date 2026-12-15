import test from "node:test";
import assert from "node:assert/strict";
import { apiErrorMessage } from "../src/services/apiErrors.js";

test("401 is invalid credentials, not connectivity", () => {
  const m = apiErrorMessage({ status: 401, detail: "Incorrect email or password" });
  assert.match(m, /Incorrect email or password/);
  assert.match(m, /غير صحيحة/);
  assert.doesNotMatch(m, /internet|CORS/);
});
test("403, 503, 5xx are distinct", () => {
  assert.match(apiErrorMessage({ status: 403 }), /403/);
  assert.match(apiErrorMessage({ status: 503 }), /503/);
  assert.match(apiErrorMessage({ status: 500 }), /server error \(500\)/);
});
test("network block names CORS/config, timeout names waking", () => {
  assert.match(apiErrorMessage({ kind: "network" }), /CORS/);
  assert.match(apiErrorMessage({ kind: "timeout" }), /waking up/);
});
test("other statuses fall back to detail", () => {
  assert.equal(apiErrorMessage({ status: 422 }), null);
});
