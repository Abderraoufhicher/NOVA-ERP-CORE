import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import {
  PROJECT_READ_ROLES, PROJECT_FINANCIAL_ROLES,
  PROJECT_NO_FINANCIALS_ROLES, PROJECT_CREATE_ROLES,
  PROJECT_MANAGE_ROLES, PROJECT_TRANSITIONS, PROJECT_STATUSES,
  TEAM_ROLES, PHASE_STATUSES, MILESTONE_STATUSES, DOCUMENT_TYPES,
  COST_CATEGORIES, PRIORITIES, REPORT_NAMES, cleanPayload, fmtMoney,
  validateProjectForm, validateMaterialLines, materialRequestTotal,
  validateExpenseForm, validateLaborForm, validateBudgetLines,
  validatePolicyForm, sortRows, isMaterialRequestEditable,
  canSeeFinancials,
} from "../src/projects/projectHelpers.js";
import { projectLabels, enumLabel } from "../src/projects/projectLabels.js";

const src = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const read = (name) => readFileSync(join(src, name), "utf8");

test("project labels have exact ar/fr/en parity, no blanks", () => {
  const keys = Object.keys(projectLabels.en).sort();
  assert.ok(keys.length > 200, `only ${keys.length} label keys`);
  for (const language of ["ar", "fr"]) {
    assert.deepEqual(Object.keys(projectLabels[language]).sort(), keys,
      language);
  }
  for (const [language, labels] of Object.entries(projectLabels)) {
    for (const [key, value] of Object.entries(labels)) {
      assert.equal(typeof value, "string", `${language}.${key}`);
      assert.ok(value.trim().length > 0, `${language}.${key} blank`);
    }
  }
});

test("every server enum value has a label in all languages", () => {
  const groups = [
    ["st", [...PROJECT_STATUSES, ...PHASE_STATUSES, ...MILESTONE_STATUSES,
      "pending_approval", "revision_requested", "rejected",
      "submitted", "void", "issued", "received", "posted", "closed",
      "paid", "unpaid", "partially_paid", "superseded"]],
    ["cat", COST_CATEGORIES],
    ["pri", PRIORITIES],
    ["team", TEAM_ROLES],
    ["doc", DOCUMENT_TYPES],
    ["rep", REPORT_NAMES],
  ];
  for (const [prefix, values] of groups) {
    for (const value of values) {
      for (const language of ["ar", "fr", "en"]) {
        assert.ok(projectLabels[language][`${prefix}_${value}`],
          `${language} missing ${prefix}_${value}`);
      }
    }
  }
  assert.equal(REPORT_NAMES.length, 10);
  assert.equal(enumLabel(projectLabels.en, "st", "unknown_value"),
    "unknown value");
});

test("role gates mirror the permission matrix / routers", () => {
  // Scoped + quantity-only roles can open the workspace.
  for (const role of ["project_engineer", "employee",
    "warehouse_manager", "warehouse_user", "accounts_manager",
    "accounts_clerk"]) {
    assert.ok(PROJECT_READ_ROLES.includes(role), role);
  }
  // HR / sales_user / procurement_user have no projects read.
  for (const role of ["hr_manager", "sales_user", "procurement_user",
    "viewer", "requester"]) {
    assert.ok(!PROJECT_READ_ROLES.includes(role), role);
  }
  // Finance redaction: engineer/employee/warehouse see no money.
  for (const role of PROJECT_NO_FINANCIALS_ROLES) {
    assert.equal(canSeeFinancials(role), false, role);
    assert.ok(!PROJECT_FINANCIAL_ROLES.includes(role), role);
  }
  // Creation denied to engineer/employee/finance/accounts server-side.
  for (const role of ["project_engineer", "employee",
    "finance_manager", "accounts_manager", "accounts_clerk"]) {
    assert.ok(!PROJECT_CREATE_ROLES.includes(role), role);
  }
  assert.deepEqual([...PROJECT_MANAGE_ROLES].sort(),
    ["company_admin", "operations_manager", "project_manager"]);
  // Nav list in CompanyWorkspace matches PROJECT_READ_ROLES exactly.
  const jsx = read("CompanyWorkspace.jsx");
  const match = jsx.match(/canViewProjects = \[(.*?)\]\.includes/);
  assert.ok(match, "canViewProjects not found");
  const navRoles = [...match[1].matchAll(/"([^"]+)"/g)]
    .map((entry) => entry[1]).sort();
  assert.deepEqual(navRoles, [...PROJECT_READ_ROLES].sort());
});

test("lifecycle transitions mirror the backend map", () => {
  assert.deepEqual(PROJECT_TRANSITIONS.draft,
    ["pending", "cancelled", "archived"]);
  assert.deepEqual(PROJECT_TRANSITIONS.archived, []);
  assert.ok(PROJECT_TRANSITIONS.active.includes("completed"));
  for (const [from, targets] of Object.entries(PROJECT_TRANSITIONS)) {
    assert.ok(PROJECT_STATUSES.includes(from), from);
    for (const target of targets) {
      assert.ok(PROJECT_STATUSES.includes(target), target);
    }
  }
});

test("validation helpers reject bad input, accept good input", () => {
  assert.deepEqual(validateProjectForm({
    name: "Tower A", contract_value: "100", approved_budget: "80",
    estimated_cost: "70", completion_percent: "10", currency: "AED",
    start_date: "2026-01-01", end_date: "2026-12-31",
  }), []);
  assert.ok(validateProjectForm({ name: "x" }).includes("errName"));
  assert.ok(validateProjectForm({
    name: "Tower", currency: "AE",
  }).includes("errCurrency"));
  assert.ok(validateProjectForm({
    name: "Tower", start_date: "2026-02-01", end_date: "2026-01-01",
  }).includes("errDates"));
  assert.ok(validateProjectForm({
    name: "Tower", completion_percent: "101",
  }).includes("errPercent"));

  const lines = [
    { item_description: "Cement", quantity: "10", unit: "bag",
      estimated_unit_price: "25" },
    { item_description: "Steel", quantity: 2, unit: "t",
      estimated_unit_price: 100 },
  ];
  assert.deepEqual(validateMaterialLines(lines), []);
  assert.equal(materialRequestTotal(lines), 450);
  assert.ok(validateMaterialLines([]).includes("errLines"));
  assert.ok(validateMaterialLines([
    { item_description: "x", quantity: "0", unit: "",
      estimated_unit_price: "-1" },
  ]).length >= 3);

  assert.deepEqual(validateExpenseForm({
    expense_number: "EXP-1", description: "Fuel", amount: "50",
    tax_amount: "2.5", expense_date: "2026-01-01",
  }), []);
  assert.ok(validateExpenseForm({}).includes("errNumber"));
  assert.deepEqual(validateLaborForm({
    membership_id: "m1", work_date: "2026-01-01", hours: "8",
    hourly_rate: "20",
  }), []);
  assert.ok(validateLaborForm({
    membership_id: "m1", work_date: "2026-01-01", hours: "800",
    hourly_rate: "20",
  }).includes("errHours"));
  assert.ok(validateBudgetLines([
    { category: "material", phase_id: "", amount: "10" },
    { category: "material", phase_id: "", amount: "5" },
  ], "increase").includes("errDuplicateLine"));
  assert.deepEqual(validateBudgetLines([
    { category: "material", phase_id: "p1", amount: "10" },
    { category: "material", phase_id: "p2", amount: "5" },
  ], "increase budget"), []);
  assert.ok(validatePolicyForm({
    name: "Big orders", min_amount: "100", max_amount: "50",
    levels: [{ approver_role: "general_manager",
      approver_membership_id: "m1" }],
  }).length >= 2);
  assert.deepEqual(validatePolicyForm({
    name: "Big orders", min_amount: "100", max_amount: "",
    levels: [{ approver_role: "general_manager",
      approver_membership_id: "" }],
  }), []);
});

test("payload cleaning, money formatting, sorting, editable states", () => {
  assert.deepEqual(cleanPayload({
    a: " x ", b: "", c: null, d: undefined, e: 0, f: false,
  }), { a: "x", e: 0, f: false });
  assert.equal(fmtMoney(null, "AED"), "—");
  assert.ok(fmtMoney("1234.5", "AED").includes("AED"));
  const rows = [{ n: "b", v: "10" }, { n: "a", v: "2" },
    { n: "c", v: null }];
  assert.deepEqual(sortRows(rows, "v").map((row) => row.n),
    ["a", "b", "c"]);
  assert.deepEqual(sortRows(rows, "n", "desc").map((row) => row.n),
    ["c", "b", "a"]);
  assert.equal(isMaterialRequestEditable("draft"), true);
  assert.equal(isMaterialRequestEditable("revision_requested"), true);
  assert.equal(isMaterialRequestEditable("approved"), false);
});

test("API client covers every project endpoint family", () => {
  const client = read("services/projects.js");
  const fragments = [
    "/dashboard", "/portfolio", "/transition", "/profitability",
    "/my-assignments", "/member-picker", "/employees/",
    "/cost-centers", "/team",
    "/phases", "/milestones", "/plan", "/documents", "/download",
    "/notes", "/history", "/timeline", "/material-requests",
    "/attachments", "/traceability",
    "/project-material-approvals/pending",
    "/project-material-approval-policies", "/estimates", "/budget",
    "/budget-revisions", "/expenses", "/labor-entries",
    "/materials/reserve", "/materials/reservations/",
    "/materials/issue", "/materials/return", "/materials/transfer",
    "/financials", "/reports",
  ];
  for (const fragment of fragments) {
    assert.ok(client.includes(fragment), `missing ${fragment}`);
  }
  assert.ok(client.includes('format: "csv"'), "CSV export missing");
  // No mock/fake data anywhere in the project frontend.
  const files = ["ProjectsWorkspace.jsx",
    ...readdirSync(join(src, "projects"))
      .map((name) => `projects/${name}`)];
  for (const file of files) {
    const text = read(file);
    assert.ok(!/mock|fake|dummy|placeholder data/i.test(text),
      `${file} mentions mock data`);
  }
});

test("workspace wires all screens and permission-aware tabs", () => {
  const workspace = read("ProjectsWorkspace.jsx");
  for (const screen of ["dashboard", "directory", "inbox", "policies",
    "reports", "costCenters", "overview", "team", "plan", "budget",
    "materialRequests", "procurement", "materials", "expenses",
    "labor", "financials", "activity", "documents"]) {
    assert.ok(workspace.includes(`"${screen}"`), `missing ${screen}`);
  }
  // Financial tabs are gated; confirm dialogs guard critical actions.
  assert.ok(workspace.includes("financial ? ["));
  assert.ok(workspace.includes("ConfirmDialog"));
  assert.ok(workspace.includes("allowed_transitions"));
});

test("member picker + policy cap clearing are wired (Batch 5)", () => {
  const workspace = read("ProjectsWorkspace.jsx");
  assert.ok(workspace.includes("getProjectMemberPicker"));
  assert.ok(!workspace.includes("getCompanyMembers"),
    "workspace must not use the admin/HR member directory");
  const shared = read("projects/shared.jsx");
  assert.ok(shared.includes("member.membership_id"));
  assert.ok(shared.includes("member.company_role"));
  const requests = read("projects/ProjectMaterialRequests.jsx");
  // Clearing max_amount sends explicit null, not an omitted field.
  assert.ok(requests.includes("max_amount: form.max_amount"));
  assert.ok(requests.includes("? null : Number(form.max_amount)"));
  assert.ok(!requests.includes("delete payload.max_amount"));
});
