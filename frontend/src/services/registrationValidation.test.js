import test from "node:test";
import assert from "node:assert/strict";
import { validatePasswordConfirmation } from "./registrationValidation.js";

test("password confirmation requires both fields", () => {
  assert.equal(validatePasswordConfirmation("", ""), "required");
  assert.equal(validatePasswordConfirmation("StrongPass123", ""), "required");
  assert.equal(validatePasswordConfirmation("", "StrongPass123"), "required");
});

test("password confirmation rejects genuinely different values", () => {
  assert.equal(
    validatePasswordConfirmation("StrongPass123", "StrongPass124"),
    "passwordMismatch",
  );
});

test("password confirmation accepts exact matching values", () => {
  assert.equal(
    validatePasswordConfirmation("StrongPass123", "StrongPass123"),
    null,
  );
});
