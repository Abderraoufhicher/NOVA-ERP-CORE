import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const src = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const read = (name) => readFileSync(join(src, name), "utf8");

// Read roles per module, mirroring app/permissions.py PERMISSION_MATRIX
// (roles_with_access(module, "read")). Nav visibility must match the
// backend exactly: a missing role hides a module the API allows, an
// extra role shows a screen that only returns 403.
const EXPECTED_READ_ROLES = {
  canViewSales: ["accounts_clerk", "accounts_manager", "board_member", "company_admin", "company_admin_limited", "customer_service_agent", "customer_service_manager", "finance_manager", "general_manager", "internal_auditor", "operations_manager", "procurement_manager", "procurement_user", "production_manager", "production_planner", "project_manager", "sales_manager", "sales_user"],
  canViewProjects: ["accounts_clerk", "accounts_manager", "board_member", "company_admin", "company_admin_limited", "employee", "finance_manager", "general_manager", "internal_auditor", "operations_manager", "procurement_manager", "production_manager", "project_engineer", "project_manager", "quality_manager", "sales_manager", "warehouse_manager", "warehouse_user"],
  canViewFixedAssets: ["accounts_clerk", "accounts_manager", "board_member", "company_admin", "company_admin_limited", "finance_manager", "general_manager", "internal_auditor"],
  canViewQuality: ["board_member", "company_admin", "company_admin_limited", "customer_service_agent", "customer_service_manager", "general_manager", "internal_auditor", "operations_manager", "procurement_manager", "procurement_user", "production_manager", "production_planner", "production_supervisor", "project_manager", "quality_manager", "quality_user", "warehouse_manager", "warehouse_user"],
  canViewManufacturing: ["board_member", "company_admin", "company_admin_limited", "customer_service_manager", "finance_manager", "general_manager", "internal_auditor", "operations_manager", "procurement_manager", "procurement_user", "production_manager", "production_operator", "production_planner", "production_supervisor", "project_manager", "quality_manager", "quality_user", "sales_manager", "sales_user", "warehouse_manager", "warehouse_user"],
  canViewCustomerService: ["accounts_manager", "board_member", "company_admin", "company_admin_limited", "customer_service_agent", "customer_service_manager", "finance_manager", "general_manager", "internal_auditor", "operations_manager", "production_manager", "quality_manager", "quality_user", "sales_manager", "sales_user"],
};

test("company nav visibility matches the backend permission matrix", () => {
  const jsx = read("CompanyWorkspace.jsx");
  for (const [variable, expected] of Object.entries(EXPECTED_READ_ROLES)) {
    const match = jsx.match(new RegExp(`${variable} = \\[(.*?)\\]\\.includes`));
    assert.ok(match, `${variable} list not found`);
    const actual = [...match[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]).sort();
    assert.deepEqual(actual, [...expected].sort(), variable);
  }
});

test("new module nav labels exist in ar, fr and en", () => {
  const jsx = read("CompanyWorkspace.jsx");
  for (const key of ["sales", "projects", "fixedAssets", "quality", "manufacturing", "customerService"]) {
    const count = [...jsx.matchAll(new RegExp(`^\\s+${key}: "`, "gm"))].length;
    assert.equal(count, 3, `${key} should have ar/fr/en labels`);
  }
});

test("design system is imported last so it consolidates legacy CSS", () => {
  const main = read("main.jsx");
  const imports = [...main.matchAll(/^import "(\.\/[^"]+\.css)";/gm)].map((m) => m[1]);
  assert.equal(imports.at(-1), "./design-system/index.css");
  const tokens = read("design-system/tokens.css");
  for (const token of ["--ds-color-accent", "--ds-space-4", "--ds-text-md", "--ds-radius-lg", "--ds-shadow-md", "--ds-focus-ring"]) {
    assert.ok(tokens.includes(token), `missing token ${token}`);
  }
});

test("user trigger pairs surface background with text token (no white-on-white)", () => {
  const shell = read("design-system/shell.css");
  const rule = shell.match(/\.nova-user-trigger\s*\{([^}]*)\}/);
  assert.ok(rule, "design-system shell.css must restate .nova-user-trigger");
  assert.match(rule[1], /color:\s*var\(--ds-color-text\)/);
  assert.match(rule[1], /background:\s*var\(--ds-color-surface\)/);
});

test("desktop sidebar toggle stays in flow (no fixed-position overlap)", () => {
  const shell = read("design-system/shell.css");
  const rule = shell.match(/\.nova-desktop-sidebar-toggle\s*\{([^}]*)\}/);
  assert.ok(rule, "design-system shell.css must restate .nova-desktop-sidebar-toggle");
  assert.match(rule[1], /position:\s*static\s*!important/);
  assert.match(rule[1], /inset:\s*auto\s*!important/);
});

test("new workspaces contain no placeholder or dead buttons", () => {
  for (const file of ["SalesWorkspace.jsx", "ManufacturingWorkspace.jsx", "QualityWorkspace.jsx", "CustomerServiceWorkspace.jsx", "ProjectsWorkspace.jsx", "FixedAssetsWorkspace.jsx"]) {
    const code = read(file);
    assert.doesNotMatch(code, /onClick=\{\(\) => \{\}\}|href="#"|href=\{"#"\}/, file);
  }
});

test("procurement/inventory/HR nav visibility matches backend access", () => {
  const jsx = read("CompanyWorkspace.jsx");
  const expected = {
    // Backend INVENTORY_READ_ROLES: matrix inventory-read union
    // procurement READ_ROLES, minus viewer.
    canViewInventory: ["accounts_clerk", "accounts_manager", "board_member", "company_admin", "company_admin_limited", "customer_service_agent", "customer_service_manager", "finance_manager", "general_manager", "internal_auditor", "operations_manager", "procurement_manager", "procurement_user", "production_manager", "production_operator", "production_planner", "production_supervisor", "project_manager", "quality_manager", "quality_user", "sales_manager", "sales_user", "warehouse_manager", "warehouse_user"],
    // Matrix procurement-read intersected with backend commercial
    // READ_ROLES: no shown section may 403 on load.
    canViewProcurement: ["accounts_manager", "board_member", "company_admin", "company_admin_limited", "finance_manager", "general_manager", "internal_auditor", "operations_manager", "procurement_manager", "procurement_user", "project_manager", "quality_manager"],
    canViewEmployees: ["company_admin", "company_admin_limited", "hr_manager", "procurement_manager"],
    // Sensitive HR registers are backend-restricted to admin/HR.
    canViewHumanResources: ["company_admin", "hr_manager"],
  };
  for (const [variable, roles] of Object.entries(expected)) {
    const match = jsx.match(new RegExp(`${variable} = \\[(.*?)\\]\\.includes`));
    assert.ok(match, `${variable} list not found`);
    const actual = [...match[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]).sort();
    assert.deepEqual(actual, [...roles].sort(), variable);
  }
  for (const section of ["vendors", "supplierQuotations", "purchaseOrders", "items", "paymentTerms", "procurementReports"]) {
    assert.ok(jsx.includes(`"${section}"`), section);
  }
  assert.match(jsx, /\["vendors", "supplierQuotations", "purchaseOrders", "items", "paymentTerms", "procurementReports"\]\.includes\(section\.id\) \|\| canViewProcurement/);
  assert.match(jsx, /section\.id !== "inventory" \|\| canViewInventory/);
  assert.match(jsx, /section\.id !== "employees" \|\| canViewEmployees/);
  assert.match(jsx, /section\.id !== "humanResources" \|\| canViewHumanResources/);
});

test("operations extras is in the desktop workspace groups", () => {
  const jsx = read("CompanyWorkspace.jsx");
  const groups = jsx.match(/const workspaceGroups = \[([\s\S]*?)\n\];/);
  assert.ok(groups, "workspaceGroups not found");
  assert.match(groups[1], /"operationsExtras"/);
});

test("purchase orders directory imports the shared material catalog loader", () => {
  const jsx = read("PurchaseOrdersDirectory.jsx");
  assert.match(jsx, /import \{ loadSharedMaterialCatalog \} from "\.\/services\/materialCatalog";/);
});

test("sales workspace shows a loading indicator instead of the empty state", () => {
  const jsx = read("SalesWorkspace.jsx");
  assert.match(jsx, /const \[loading, setLoading\] = useState\(true\);/);
  assert.match(jsx, /loading \? <p role="status">\{t\.loading\}<\/p> : <p>\{t\.empty\}<\/p>/);
});

test("operations extras gates audit/signatory/receive by backend roles", () => {
  const jsx = read("OperationsExtrasWorkspace.jsx");
  assert.match(jsx, /canViewAudit = \["company_admin", "internal_auditor"\]\.includes\(userRole\)/);
  assert.match(jsx, /canCreateSignatory = userRole === "company_admin"/);
  assert.match(jsx, /\.\.\.\(canViewAudit \? \{ audit: getAuditEvents \} : \{\}\)/);
  assert.match(jsx, /\{canViewAudit && <Panel title=\{t\.audit\}/);
  assert.match(jsx, /\{canCreateSignatory && <form/);
  const shell = read("CompanyWorkspace.jsx");
  assert.match(shell, /<OperationsExtrasWorkspace company=\{selectedCompany\} language=\{language\} userRole=\{currentMembershipRole\} \/>/);
});

test("employees page only loads permission audit for membership managers", () => {
  const jsx = read("EmployeeManagement.jsx");
  assert.match(jsx, /\["company_admin", "company_admin_limited", "procurement_manager"\][\s\S]{0,80}\.includes\(ownRole\)/);
});
