// Project Management (Batch 4) frontend contract: role gates mirroring
// app/permissions.py + the project routers, lifecycle/enum mirrors, and
// pure validation/list helpers. Dependency-free so node --test covers it.
// The server is the authority; these gates only decide what the UI
// offers, so a stale gate degrades to a server 403, never access.

// Roles with projects "read" in the permission matrix. Scoped roles
// (project_manager/project_engineer/employee) only see assigned
// projects; the server 404s everything else.
export const PROJECT_READ_ROLES = [
  "company_admin", "company_admin_limited", "general_manager",
  "finance_manager", "board_member", "internal_auditor",
  "operations_manager", "procurement_manager", "accounts_manager",
  "accounts_clerk", "sales_manager", "quality_manager",
  "production_manager", "project_manager", "project_engineer",
  "warehouse_manager", "warehouse_user", "employee",
];
// Roles that see project money (FINANCIAL_ROLES in enterprise_projects).
export const PROJECT_FINANCIAL_ROLES = [
  "company_admin", "company_admin_limited", "general_manager",
  "finance_manager", "operations_manager", "project_manager",
  "procurement_manager", "accounts_manager", "accounts_clerk",
  "board_member", "internal_auditor",
];
// Engineers/employees/warehouse: quantities + progress, money redacted.
export const PROJECT_NO_FINANCIALS_ROLES = [
  "project_engineer", "employee", "warehouse_manager", "warehouse_user",
];
export const PROJECT_PROFIT_ROLES = [
  "company_admin", "general_manager", "finance_manager",
  "board_member", "internal_auditor",
];
// Create: matrix create minus router-denied roles (engineer/employee/
// finance/accounts work on existing projects only).
export const PROJECT_CREATE_ROLES = [
  "company_admin", "general_manager", "operations_manager",
  "project_manager",
];
// Edit structure / lifecycle transitions (PROJECT_MANAGE_ROLES; GM has
// no matrix update so transitions by GM fail server-side — excluded).
export const PROJECT_MANAGE_ROLES = [
  "company_admin", "operations_manager", "project_manager",
];
export const PROJECT_DELETE_ROLES = ["company_admin"];
export const COST_CENTER_WRITE_ROLES = [
  "company_admin", "general_manager", "finance_manager",
  "operations_manager",
];
// Estimates + budget-revision proposals + expense/labour approval
// (EXPENSE_APPROVER_ROLES intersected with matrix update/approve).
export const PROJECT_FINANCE_WRITE_ROLES = [
  "company_admin", "finance_manager", "operations_manager",
  "project_manager", "accounts_manager",
];
export const BUDGET_APPROVER_ROLES = [
  "company_admin", "general_manager", "finance_manager",
];
export const EXPENSE_CREATE_ROLES = [
  "company_admin", "finance_manager", "operations_manager",
  "project_manager", "accounts_manager", "accounts_clerk",
];
export const EXPENSE_APPROVER_ROLES = [
  "company_admin", "finance_manager", "operations_manager",
  "project_manager", "accounts_manager",
];
export const EXPENSE_VOID_ROLES = [
  "company_admin", "general_manager", "finance_manager",
  "accounts_manager",
];
export const EXPENSE_PAYMENT_ROLES = [
  "company_admin", "finance_manager", "accounts_manager",
  "accounts_clerk",
];
export const MATERIAL_WRITE_ROLES = [
  "company_admin", "general_manager", "operations_manager",
  "project_manager", "warehouse_manager", "warehouse_user",
  "procurement_manager",
];
export const POLICY_READ_ROLES = [
  "company_admin", "general_manager", "operations_manager",
  "project_manager", "finance_manager", "procurement_manager",
  "internal_auditor",
];
export const POLICY_WRITE_ROLES = [
  "company_admin", "general_manager", "operations_manager",
];
export const APPROVER_ROLES = [
  "company_admin", "general_manager", "operations_manager",
  "project_manager", "finance_manager", "procurement_manager",
  "accounts_manager",
];
// Material requests: matrix create on projects (scoped roles included;
// finance/accounts are denied by the router's project-status/engineer
// rules in practice, so they are not offered creation).
export const MATERIAL_REQUEST_CREATE_ROLES = [
  "company_admin", "operations_manager", "project_manager",
  "project_engineer", "employee",
];
export const REPORT_ROLES = PROJECT_FINANCIAL_ROLES;

export const hasRole = (roles, role) => roles.includes(role);
export const canSeeFinancials = (role) =>
  hasRole(PROJECT_FINANCIAL_ROLES, role);
export const isScopedRole = (role) =>
  ["project_manager", "project_engineer", "employee"].includes(role);

export const PROJECT_STATUSES = [
  "draft", "pending", "approved", "active", "on_hold", "completed",
  "cancelled", "archived", "tender", "planned",
];
// Mirror of PROJECT_TRANSITIONS (project_models.py). The API also
// returns allowed_transitions per project; prefer that when present.
export const PROJECT_TRANSITIONS = {
  draft: ["pending", "cancelled", "archived"],
  pending: ["approved", "draft", "cancelled"],
  approved: ["active", "cancelled"],
  active: ["on_hold", "completed", "cancelled"],
  on_hold: ["active", "completed", "cancelled"],
  completed: ["archived"],
  cancelled: ["archived"],
  archived: [],
  tender: ["planned", "pending", "cancelled"],
  planned: ["pending", "draft", "cancelled"],
};
export const TEAM_ROLES = [
  "project_manager", "engineer", "site_engineer", "supervisor",
  "accountant", "procurement_officer", "quality_engineer",
  "safety_officer", "member", "viewer",
];
export const PHASE_STATUSES = [
  "not_started", "in_progress", "on_hold", "completed", "cancelled",
];
export const MILESTONE_STATUSES = [
  "pending", "achieved", "missed", "cancelled",
];
export const DOCUMENT_TYPES = [
  "contract", "drawing", "permit", "report", "photo",
  "correspondence", "other",
];
export const COST_CATEGORIES = [
  "material", "labor", "subcontract", "equipment", "other",
];
export const PRIORITIES = ["low", "normal", "high", "urgent"];
export const MATERIAL_REQUEST_STATUSES = [
  "draft", "pending_approval", "approved", "rejected",
  "revision_requested", "cancelled",
];
export const EXPENSE_STATUSES = [
  "draft", "submitted", "approved", "rejected", "void",
];
export const REPORT_NAMES = [
  "budget_vs_actual", "budget_vs_committed", "procurement",
  "material_consumption", "supplier_invoices", "expenses",
  "payments_outstanding", "cost_by_category", "cost_by_phase",
  "profitability",
];

// ------------------------------------------------------------ formatting
export const num = (value) => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
};
export const fmtMoney = (value, currency) => {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return String(value);
  const text = parsed.toLocaleString(undefined, {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  });
  return currency ? `${text} ${currency}` : text;
};
export const fmtQty = (value) => {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed)
    ? parsed.toLocaleString(undefined, { maximumFractionDigits: 4 })
    : String(value);
};

// Strip empty strings/undefined so optional API fields stay unset
// (sending "" for ids/dates would fail server validation).
export function cleanPayload(payload) {
  const out = {};
  for (const [key, value] of Object.entries(payload || {})) {
    if (value === undefined || value === null) continue;
    if (typeof value === "string" && value.trim() === "") continue;
    out[key] = typeof value === "string" ? value.trim() : value;
  }
  return out;
}

// ------------------------------------------------------------ validation
// Each validator returns a list of error keys (label keys in
// projectLabels) — empty means valid. Server validation still applies.
export function validateProjectForm(form) {
  const errors = [];
  if (!form.name || form.name.trim().length < 2) errors.push("errName");
  for (const key of ["contract_value", "approved_budget",
    "estimated_cost"]) {
    if (form[key] !== "" && form[key] !== undefined
      && !(num(form[key]) >= 0)) errors.push("errAmount");
  }
  if (form.completion_percent !== "" && form.completion_percent !== undefined
    && (num(form.completion_percent) < 0
      || num(form.completion_percent) > 100)) errors.push("errPercent");
  if (form.currency && !/^[A-Za-z]{3}$/.test(form.currency.trim())) {
    errors.push("errCurrency");
  }
  if (form.start_date && form.end_date
    && form.end_date < form.start_date) errors.push("errDates");
  if (form.actual_start_date && form.actual_end_date
    && form.actual_end_date < form.actual_start_date) {
    errors.push("errDates");
  }
  return [...new Set(errors)];
}

export function validateMaterialLines(lines) {
  const errors = [];
  if (!lines || !lines.length) errors.push("errLines");
  for (const line of lines || []) {
    if (!line.item_description
      || line.item_description.trim().length < 2) errors.push("errLineItem");
    if (!(num(line.quantity) > 0)) errors.push("errLineQty");
    if (!line.unit || !line.unit.trim()) errors.push("errLineUnit");
    if (!(num(line.estimated_unit_price) >= 0)) errors.push("errAmount");
  }
  return [...new Set(errors)];
}

export const materialLineTotal = (line) =>
  num(line.quantity) * num(line.estimated_unit_price);
export const materialRequestTotal = (lines) =>
  (lines || []).reduce((sum, line) => sum + materialLineTotal(line), 0);

export function validateExpenseForm(form) {
  const errors = [];
  if (!form.expense_number || form.expense_number.trim().length < 2) {
    errors.push("errNumber");
  }
  if (!form.description || form.description.trim().length < 3) {
    errors.push("errDescription");
  }
  if (!form.expense_date) errors.push("errDate");
  if (!(num(form.amount) > 0)) errors.push("errAmount");
  if (!(num(form.tax_amount || 0) >= 0)) errors.push("errAmount");
  return [...new Set(errors)];
}

export function validateLaborForm(form) {
  const errors = [];
  if (!form.membership_id) errors.push("errMember");
  if (!form.work_date) errors.push("errDate");
  if (!(num(form.hours) > 0) || num(form.hours) > 744) {
    errors.push("errHours");
  }
  if (!(num(form.hourly_rate) >= 0)) errors.push("errAmount");
  return [...new Set(errors)];
}

export function validateBudgetLines(lines, reason) {
  const errors = [];
  if (!reason || reason.trim().length < 3) errors.push("errReason");
  if (!lines || !lines.length) errors.push("errLines");
  const seen = new Set();
  for (const line of lines || []) {
    if (!COST_CATEGORIES.includes(line.category)) errors.push("errCategory");
    if (!(num(line.amount) >= 0)) errors.push("errAmount");
    const key = `${line.category}|${line.phase_id || ""}`;
    if (seen.has(key)) errors.push("errDuplicateLine");
    seen.add(key);
  }
  return [...new Set(errors)];
}

export function validatePolicyForm(form) {
  const errors = [];
  if (!form.name || form.name.trim().length < 2) errors.push("errName");
  if (!(num(form.min_amount || 0) >= 0)) errors.push("errAmount");
  if (form.max_amount !== "" && form.max_amount !== undefined
    && form.max_amount !== null
    && !(num(form.max_amount) > num(form.min_amount || 0))) {
    errors.push("errMaxAmount");
  }
  for (const level of form.levels || []) {
    const hasRoleValue = Boolean(level.approver_role);
    const hasMember = Boolean(level.approver_membership_id);
    if (hasRoleValue === hasMember) errors.push("errPolicyLevel");
  }
  return [...new Set(errors)];
}

// ------------------------------------------------------------ list utils
export function sortRows(rows, key, direction = "asc") {
  if (!key) return [...(rows || [])];
  const factor = direction === "desc" ? -1 : 1;
  return [...(rows || [])].sort((a, b) => {
    const left = a?.[key];
    const right = b?.[key];
    if (left === null || left === undefined) return 1;
    if (right === null || right === undefined) return -1;
    const leftNum = Number(left);
    const rightNum = Number(right);
    if (Number.isFinite(leftNum) && Number.isFinite(rightNum)
      && String(left).trim() !== "" && String(right).trim() !== "") {
      return (leftNum - rightNum) * factor;
    }
    return String(left).localeCompare(String(right)) * factor;
  });
}

// Editable material-request states (server: draft / revision rounds).
export const isMaterialRequestEditable = (status) =>
  ["draft", "revision_requested", "rejected"].includes(status);
export const isProjectReadOnly = (status) =>
  ["completed", "cancelled", "archived"].includes(status);
