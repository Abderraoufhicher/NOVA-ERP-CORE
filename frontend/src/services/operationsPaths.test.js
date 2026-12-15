import test from "node:test";
import assert from "node:assert/strict";
import {
  MANUFACTURING_READ_ROLES, CUSTOMER_SERVICE_READ_ROLES,
  MFG_COST_VIEW_ROLES, productionOrderActions, operationActions,
  TICKET_TRANSITIONS, returnRequestActions, complaintActions,
  buildQuery, filterRows, paginate, stripCostFields,
} from "./operationsPaths.js";

test("nav role gates mirror the permission matrix read sets", () => {
  assert.ok(MANUFACTURING_READ_ROLES.includes("production_operator"));
  assert.ok(MANUFACTURING_READ_ROLES.includes("sales_user"));
  assert.ok(!MANUFACTURING_READ_ROLES.includes("customer_service_agent"));
  assert.ok(!MANUFACTURING_READ_ROLES.includes("accounts_manager"));
  assert.ok(!MANUFACTURING_READ_ROLES.includes("hr_manager"));
  assert.ok(CUSTOMER_SERVICE_READ_ROLES.includes("customer_service_agent"));
  assert.ok(CUSTOMER_SERVICE_READ_ROLES.includes("accounts_manager"));
  assert.ok(!CUSTOMER_SERVICE_READ_ROLES.includes("production_operator"));
  assert.ok(!CUSTOMER_SERVICE_READ_ROLES.includes("warehouse_user"));
});

test("cost view is narrower than manufacturing read", () => {
  for (const role of MFG_COST_VIEW_ROLES) {
    assert.ok(MANUFACTURING_READ_ROLES.includes(role), role);
  }
  assert.ok(!MFG_COST_VIEW_ROLES.includes("production_operator"));
  assert.ok(!MFG_COST_VIEW_ROLES.includes("sales_manager"));
});

test("production order actions follow status and role gates", () => {
  const names = (status, role) =>
    productionOrderActions(status, role).map((a) => a.action);
  assert.deepEqual(names("draft", "production_planner"),
    ["plan", "notify-delay", "cancel"]);
  assert.ok(names("planned", "general_manager").includes("approve"));
  assert.ok(!names("planned", "production_planner").includes("approve"));
  assert.ok(names("approved", "production_supervisor").includes("release"));
  assert.ok(!names("approved", "production_operator").includes("release"));
  assert.ok(names("released", "production_operator").includes("start"));
  assert.ok(!names("in_progress", "production_operator")
    .includes("complete"));
  assert.ok(names("in_progress", "production_manager")
    .includes("complete"));
  assert.deepEqual(names("closed", "sales_manager"), []);
  const reopen = productionOrderActions("closed", "company_admin")
    .find((a) => a.action === "reopen");
  assert.equal(reopen.reason, "required");
  const cancel = productionOrderActions("approved", "production_planner")
    .find((a) => a.action === "cancel");
  assert.equal(cancel.reason, "required");
});

test("operation actions require execute roles and executable orders", () => {
  assert.deepEqual(operationActions("released", "pending",
    "production_operator"), ["start", "complete"]);
  assert.deepEqual(operationActions("released", "in_progress",
    "production_supervisor"), ["pause", "complete"]);
  assert.deepEqual(operationActions("draft", "pending",
    "production_operator"), []);
  assert.deepEqual(operationActions("released", "pending",
    "production_planner"), []);
});

test("ticket transitions mirror the backend state machine", () => {
  assert.deepEqual(TICKET_TRANSITIONS.new, ["open", "assigned"]);
  assert.ok(TICKET_TRANSITIONS.open.includes("resolved"));
  assert.deepEqual(TICKET_TRANSITIONS.resolved, ["closed"]);
  assert.deepEqual(TICKET_TRANSITIONS.closed, []);
});

test("return actions follow status, type and role", () => {
  const names = (row, role) =>
    returnRequestActions(row, role).map((a) => a.action);
  assert.ok(names({ status: "requested" }, "customer_service_manager")
    .includes("authorize"));
  assert.ok(!names({ status: "requested" }, "customer_service_agent")
    .includes("authorize"));
  assert.ok(names({ status: "inspecting" }, "quality_manager")
    .includes("verify"));
  assert.ok(!names({ status: "verified", request_type: "return" },
    "customer_service_agent").includes("start-repair"));
  assert.ok(names(
    { status: "verified", request_type: "warranty_repair" },
    "customer_service_agent").includes("start-repair"));
  assert.ok(names({ status: "refund_pending_finance" }, "finance_manager")
    .includes("finance-approve-refund"));
  assert.ok(!names({ status: "refund_pending_finance" },
    "customer_service_manager").includes("finance-approve-refund"));
});

test("complaint actions gate manager and finance steps", () => {
  const names = (status, role) =>
    complaintActions(status, role).map((a) => a.action);
  assert.ok(names("pending_resolution_approval", "general_manager")
    .includes("approve-resolution"));
  assert.ok(!names("pending_resolution_approval",
    "customer_service_agent").includes("approve-resolution"));
  assert.ok(names("open", "finance_manager").includes("compensation"));
  assert.ok(!names("open", "customer_service_manager")
    .includes("compensation"));
  assert.deepEqual(names("closed", "company_admin"), []);
});

test("query builder skips empty values and encodes", () => {
  assert.equal(buildQuery({ status: "in progress", x: "", y: null }),
    "?status=in+progress");
  assert.equal(buildQuery({}), "");
});

test("search filter and pagination clamp pages", () => {
  const rows = Array.from({ length: 25 }, (_, i) => ({
    id: i, name: `Order ${i}`, status: i % 2 ? "draft" : "planned",
  }));
  assert.equal(filterRows(rows, "order 2", ["name"]).length, 6);
  assert.equal(filterRows(rows, "", ["name"]).length, 25);
  const page = paginate(rows, 99, 10);
  assert.equal(page.page, 3);
  assert.equal(page.rows.length, 5);
  assert.equal(paginate([], 5, 10).page, 1);
});

test("sales fulfillment rendering strips cost-shaped fields", () => {
  const cleaned = stripCostFields({
    fulfillment_status: "in_progress",
    estimated_total_cost: "100",
    lines: [{
      produced_quantity: "5", unit_cost: "9",
      production_orders: [{ order_number: "PO-1", labor_rate_per_hour: "3" }],
    }],
  });
  assert.deepEqual(cleaned, {
    fulfillment_status: "in_progress",
    lines: [{
      produced_quantity: "5",
      production_orders: [{ order_number: "PO-1" }],
    }],
  });
});
