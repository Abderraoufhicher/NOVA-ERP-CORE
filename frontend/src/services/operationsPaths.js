// Manufacturing (M1-M3) + Customer Service (M4) frontend contract:
// role gates mirroring app/permissions.py and the router-level role
// tuples, lifecycle transition maps mirroring the backend, and pure
// list helpers. Kept dependency-free so node --test can cover it.
// The server remains the authority; these gates only decide what the
// UI offers, so a stale gate degrades to a server 403, never access.

export const MANUFACTURING_READ_ROLES = [
  "company_admin", "company_admin_limited", "general_manager",
  "finance_manager", "board_member", "internal_auditor",
  "operations_manager", "procurement_manager", "procurement_user",
  "sales_manager", "sales_user", "quality_manager", "quality_user",
  "production_manager", "production_planner", "production_supervisor",
  "production_operator", "customer_service_manager", "project_manager",
  "warehouse_manager", "warehouse_user",
];

export const CUSTOMER_SERVICE_READ_ROLES = [
  "company_admin", "company_admin_limited", "general_manager",
  "finance_manager", "board_member", "internal_auditor",
  "operations_manager", "accounts_manager", "sales_manager",
  "sales_user", "quality_manager", "quality_user",
  "production_manager", "customer_service_manager",
  "customer_service_agent",
];

// Manufacturing router gates (manufacturing.py / _production.py /
// _automation.py). PROCESS_ROLES in the automation router also names
// sales/operations/general managers, but the permission matrix gives
// them read/approve only, so create/update gates reject them first;
// the effective set below mirrors that combined result.
export const MFG_MASTER_WRITE_ROLES = [
  "company_admin", "production_manager", "production_planner"];
export const MFG_ACTIVATE_ROLES = ["company_admin", "production_manager"];
export const MFG_PLANNER_ROLES = MFG_MASTER_WRITE_ROLES;
export const MFG_APPROVE_ROLES = [
  "company_admin", "production_manager", "operations_manager",
  "general_manager"];
export const MFG_RELEASE_ROLES = [...MFG_PLANNER_ROLES, "production_supervisor"];
export const MFG_EXECUTE_ROLES = [
  "company_admin", "production_manager", "production_supervisor",
  "production_operator"];
export const MFG_MANAGER_ROLES = ["company_admin", "production_manager"];
export const MFG_PROCESS_ROLES = MFG_MASTER_WRITE_ROLES;
// Cost visibility mirrors the server gate (M6,
// MANUFACTURING_COST_ROLES in app/permissions.py): estimated/actual
// costs, rates and accounting entries render only for these roles,
// and the API strips/403s them for everyone else. Sales fulfillment
// never carries costs at all.
export const MFG_COST_VIEW_ROLES = [
  "company_admin", "production_manager", "finance_manager",
  "general_manager"];
export const MFG_ACCOUNTING_POST_ROLES = [
  "company_admin", "production_manager", "finance_manager"];

// Customer-service router gates (customer_service.py).
export const CS_CREATE_ROLES = [
  "company_admin", "customer_service_manager",
  "customer_service_agent", "sales_user"];
export const CS_UPDATE_ROLES = [
  "company_admin", "customer_service_manager",
  "customer_service_agent"];
export const CS_MANAGER_ROLES = [
  "customer_service_manager", "company_admin", "general_manager",
  "operations_manager"];
export const CS_STRICT_MANAGER_ROLES = [
  "customer_service_manager", "company_admin"];
export const CS_FINANCE_ROLES = [
  "company_admin", "finance_manager", "accounts_manager"];
export const CS_FINANCE_VIEW_ROLES = [...CS_FINANCE_ROLES, "general_manager"];
export const CS_INTERNAL_NOTE_ROLES = [
  "customer_service_agent", "customer_service_manager",
  "company_admin", "general_manager", "internal_auditor",
  "operations_manager"];
export const CS_RETURN_VERIFY_ROLES = [
  "customer_service_manager", "company_admin", "quality_manager"];

export const hasRole = (roles, role) => roles.includes(role);

// ------------------------------------------------------------ lifecycle
export const PRODUCTION_ORDER_STATUSES = [
  "draft", "planned", "approved", "released", "in_progress",
  "partially_completed", "completed", "closed", "cancelled"];
export const EXECUTABLE_ORDER_STATUSES = [
  "released", "in_progress", "partially_completed"];

// Actions the production-order detail may offer, by status + role.
// `reason`: "required" | "optional" | null; `force` allows the
// force-complete override the API accepts with a reason.
export function productionOrderActions(status, role) {
  const actions = [];
  const add = (action, roles, statuses, extra = {}) => {
    if (statuses.includes(status) && hasRole(roles, role)) {
      actions.push({ action, reason: null, force: false, ...extra });
    }
  };
  add("plan", MFG_PLANNER_ROLES, ["draft", "planned"]);
  add("approve", MFG_APPROVE_ROLES, ["planned"]);
  add("return-to-draft", MFG_PLANNER_ROLES, ["planned", "approved"],
    { reason: "optional" });
  add("release", MFG_RELEASE_ROLES, ["approved"]);
  add("start", MFG_EXECUTE_ROLES, ["released"]);
  add("notify-delay", MFG_RELEASE_ROLES,
    PRODUCTION_ORDER_STATUSES.filter(
      (s) => !["completed", "closed", "cancelled"].includes(s)));
  add("complete", MFG_MANAGER_ROLES, EXECUTABLE_ORDER_STATUSES,
    { reason: "optional", force: true });
  add("close", MFG_MANAGER_ROLES, ["completed"], { reason: "optional" });
  add("cancel", MFG_PLANNER_ROLES,
    PRODUCTION_ORDER_STATUSES.filter(
      (s) => !["completed", "closed", "cancelled"].includes(s)),
    { reason: status === "draft" ? "optional" : "required" });
  add("reopen", MFG_MANAGER_ROLES, ["closed", "completed", "cancelled"],
    { reason: "required" });
  return actions;
}

export function operationActions(orderStatus, operationStatus, role) {
  if (!hasRole(MFG_EXECUTE_ROLES, role)) return [];
  const actions = [];
  if (EXECUTABLE_ORDER_STATUSES.includes(orderStatus)
      && ["pending", "paused"].includes(operationStatus)) {
    actions.push("start");
  }
  if (operationStatus === "in_progress") actions.push("pause");
  if ([...EXECUTABLE_ORDER_STATUSES, "completed"].includes(orderStatus)
      && ["pending", "in_progress", "paused"].includes(operationStatus)) {
    actions.push("complete");
  }
  return actions;
}

// Ticket transitions mirror TRANSITIONS in customer_service.py.
export const TICKET_TRANSITIONS = {
  new: ["open", "assigned"],
  open: ["assigned", "in_progress", "waiting_customer",
    "waiting_internal", "resolved"],
  assigned: ["open", "in_progress", "waiting_customer",
    "waiting_internal", "resolved"],
  in_progress: ["assigned", "waiting_customer", "waiting_internal",
    "resolved"],
  waiting_customer: ["in_progress", "waiting_internal", "resolved"],
  waiting_internal: ["in_progress", "waiting_customer", "resolved"],
  resolved: ["closed"],
  closed: [],
};
export const TICKET_STATUSES = Object.keys(TICKET_TRANSITIONS);
export const TICKET_CATEGORIES = [
  "general", "product", "delivery", "billing", "quality", "warranty",
  "complaint", "technical", "other"];
export const TICKET_PRIORITIES = ["low", "normal", "high", "urgent"];
export const TICKET_CHANNELS = [
  "phone", "email", "portal", "walk_in", "chat", "other"];
export const CUSTOMER_TYPES = [
  "standard", "premium", "enterprise", "government"];
export const COMMUNICATION_KINDS = [
  "customer_message", "internal_note", "phone_call", "meeting",
  "email_record"];
export const COMPLAINT_SEVERITIES = ["minor", "major", "critical"];
export const COMPLAINT_STATUSES = [
  "open", "investigating", "escalated", "pending_resolution_approval",
  "resolved", "closed", "rejected"];
export const RETURN_TYPES = [
  "return", "warranty_repair", "warranty_replacement", "refund"];
export const RETURN_STATUSES = [
  "requested", "authorized", "received", "inspecting", "verified",
  "rejected", "repair_in_progress", "replacement_approved",
  "refund_pending_finance", "completed", "closed", "cancelled"];
export const WARRANTY_COVERAGES = [
  "parts", "parts_and_labor", "full", "limited"];

// Return-request actions by status + role, mirroring the router:
// manager = _manager gate, update = matrix update, verify/finance
// have their own role tuples. Payload needs are flagged for the UI.
export function returnRequestActions(row, role) {
  const status = row?.status;
  const actions = [];
  const add = (action, roles, statuses, extra = {}) => {
    if (statuses.includes(status) && hasRole(roles, role)) {
      actions.push({ action, ...extra });
    }
  };
  add("authorize", CS_MANAGER_ROLES, ["requested"]);
  add("reject", CS_MANAGER_ROLES, ["requested"], { reason: "required" });
  add("receive", CS_UPDATE_ROLES, ["authorized"], { warehouse: true });
  add("inspect", CS_UPDATE_ROLES, ["received"], { inspect: true });
  add("verify", CS_RETURN_VERIFY_ROLES, ["inspecting"]);
  if (row?.request_type === "warranty_repair") {
    add("start-repair", CS_UPDATE_ROLES, ["verified"]);
  }
  if (row?.request_type === "warranty_replacement") {
    add("approve-replacement", CS_MANAGER_ROLES, ["verified"]);
  }
  add("execute-return", CS_MANAGER_ROLES, ["verified"],
    { executeReturn: true });
  add("finance-approve-refund", CS_FINANCE_ROLES,
    ["refund_pending_finance"], { financeRefund: true });
  add("complete", CS_UPDATE_ROLES,
    ["repair_in_progress", "replacement_approved"]);
  add("close", CS_UPDATE_ROLES, ["completed", "rejected"]);
  add("cancel", CS_UPDATE_ROLES, ["requested", "authorized"],
    { reason: "required" });
  return actions;
}

export function complaintActions(status, role) {
  const actions = [];
  const add = (action, roles, statuses, extra = {}) => {
    if (statuses.includes(status) && hasRole(roles, role)) {
      actions.push({ action, ...extra });
    }
  };
  add("investigate", CS_UPDATE_ROLES, ["open", "escalated"]);
  add("escalate", CS_UPDATE_ROLES, ["open", "investigating", "escalated"],
    { reason: "required" });
  add("submit-resolution", CS_UPDATE_ROLES,
    ["open", "investigating", "escalated"], { resolution: true });
  add("approve-resolution", CS_MANAGER_ROLES,
    ["pending_resolution_approval"]);
  add("reject-resolution", CS_MANAGER_ROLES,
    ["pending_resolution_approval"], { reason: "required" });
  add("verify-closure", CS_MANAGER_ROLES, ["resolved"]);
  add("compensation", CS_FINANCE_ROLES,
    COMPLAINT_STATUSES.filter((s) => s !== "closed"),
    { compensation: true });
  add("approve-compensation", CS_FINANCE_ROLES,
    COMPLAINT_STATUSES.filter((s) => s !== "closed"));
  return actions;
}

// ------------------------------------------------------------ list utils
export function buildQuery(params = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === "") continue;
    query.set(key, String(value));
  }
  const text = query.toString();
  return text ? `?${text}` : "";
}

export function filterRows(rows, search, keys) {
  const needle = String(search || "").trim().toLowerCase();
  if (!needle) return rows || [];
  return (rows || []).filter((row) => keys.some((key) => {
    const value = typeof key === "function" ? key(row) : row?.[key];
    return value !== null && value !== undefined
      && String(value).toLowerCase().includes(needle);
  }));
}

export function paginate(rows, page, pageSize = 10) {
  const total = (rows || []).length;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const current = Math.min(Math.max(1, page || 1), totalPages);
  return {
    rows: (rows || []).slice((current - 1) * pageSize, current * pageSize),
    page: current,
    totalPages,
    total,
  };
}

// Defense in depth for the sales manufacturing-progress view: the
// fulfillment API already returns quantities/dates only, but strip
// any cost-shaped key before rendering so a future API field cannot
// leak production costs into the sales workspace.
const COST_KEY = /cost|price|rate_per_hour|overhead/i;
export function stripCostFields(value) {
  if (Array.isArray(value)) return value.map(stripCostFields);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value)
        .filter(([key]) => !COST_KEY.test(key))
        .map(([key, entry]) => [key, stripCostFields(entry)]));
  }
  return value;
}

export const humanize = (value) => (value === null || value === undefined
  ? "—" : String(value).replaceAll("_", " "));
