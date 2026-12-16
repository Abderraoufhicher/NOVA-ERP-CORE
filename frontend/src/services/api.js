
import { resolveApiBaseUrl } from "./apiBaseUrl.js";
import { buildQuery } from "./operationsPaths.js";

const currentHostname =
  typeof window !== "undefined" ? window.location.hostname : "";

export const API_BASE_URL = resolveApiBaseUrl(currentHostname, import.meta.env);

const TOKEN_KEY = "nova_access_token";

// Browser storage is optional: private/restricted contexts may throw even on access.
function readStoredToken() {
  try { return window.localStorage.getItem(TOKEN_KEY); } catch { return null; }
}
function writeStoredToken(token) {
  try { window.localStorage.setItem(TOKEN_KEY, token); } catch { /* Login can still report storage failure via API flow. */ }
}
function removeStoredToken() {
  try { window.localStorage.removeItem(TOKEN_KEY); } catch { /* Storage is optional. */ }
}

export function getToken() {
  return readStoredToken();
}

export function saveToken(token) {
  writeStoredToken(token);
}

export function clearToken() {
  removeStoredToken();
}

function formatErrorDetail(detail) {
  if (!detail) return "The server could not complete your request.";

  if (typeof detail === "string") return detail;

  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === "string") return item;

        if (item && typeof item === "object") {
          const location = Array.isArray(item.loc)
            ? item.loc.filter((part) => part !== "body").join(" → ")
            : "";

          const message =
            typeof item.msg === "string" ? item.msg : "Invalid value";

          return location ? `${location}: ${message}` : message;
        }

        return String(item);
      })
      .filter(Boolean)
      .join(" | ");
  }

  if (typeof detail === "object") {
    return (
      detail.message ||
      detail.msg ||
      "The server returned an unexpected error."
    );
  }

  return String(detail);
}

export const API_TIMEOUT_MS = 30000;
const WAKEUP_RETRY_DELAY_MS = 1500;

function canRetryWakeup(path, options) {
  const method = String(options.method || "GET").toUpperCase();
  // Retry safe reads and login only. Never replay financial or other mutations.
  return method === "GET" || (method === "POST" && path === "/auth/login");
}

async function fetchWithTimeout(url, options) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), API_TIMEOUT_MS);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } finally {
    clearTimeout(timeoutId);
  }
}

async function request(path, options = {}) {
  const headers = {
    Accept: "application/json",
    ...(options.headers || {}),
  };

  const token = getToken();

  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  let response;
  for (let attempt = 0; attempt < 2; attempt += 1) {
    try {
      response = await fetchWithTimeout(`${API_BASE_URL}${path}`, {
        ...options,
        headers,
      });
    } catch (error) {
      if (attempt === 0 && canRetryWakeup(path, options)) {
        if (typeof window !== "undefined") {
          window.dispatchEvent(new CustomEvent("nova:server-waking"));
        }
        await new Promise((resolve) => setTimeout(resolve, WAKEUP_RETRY_DELAY_MS));
        continue;
      }
      if (error?.name === "AbortError") {
        throw new Error("NOVA server request timed out. Please try again.");
      }
      throw new Error(
        "Unable to connect to NOVA server. Check your internet connection."
      );
    }

    if (response.status !== 503 || attempt !== 0 || !canRetryWakeup(path, options)) {
      break;
    }
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("nova:server-waking"));
    }
    await new Promise((resolve) => setTimeout(resolve, WAKEUP_RETRY_DELAY_MS));
  }

  const contentType = response.headers.get("content-type") || "";
  let data = null;

  try {
    if (contentType.includes("application/json")) {
      const responseText = await response.text();
      data = responseText ? JSON.parse(responseText) : null;
    } else {
      data = await response.text();
    }
  } catch {
    data = null;
  }

  if (!response.ok) {
    const detail =
      data && typeof data === "object"
        ? data.detail || data.message
        : data;

    if (response.status === 401 && token) {
      clearToken();
      if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("nova:session-expired"));
      const error = new Error("Your NOVA session has expired or is invalid. Please sign in again.");
      error.status = 401;
      throw error;
    }

    if (response.status === 503) {
      const error = new Error("الخدمة تستيقظ، حاول بعد دقيقة");
      error.status = 503;
      throw error;
    }

    const error = new Error(formatErrorDetail(detail));
    error.status = response.status;
    throw error;
  }

  return data;
}

function postJson(path, body = {}) {
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function patchJson(path, body = {}) {
  return request(path, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function readPersonalStandardViews(companyId, moduleName) {
  const key = `nova:standard-views:${String(companyId)}:${String(moduleName)}`;
  try {
    const value = window.localStorage.getItem(key);
    const parsed = value ? JSON.parse(value) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writePersonalStandardViews(companyId, moduleName, views) {
  const key = `nova:standard-views:${String(companyId)}:${String(moduleName)}`;
  try {
    window.localStorage.setItem(key, JSON.stringify(views));
  } catch {
    throw new Error("Unable to save this personal view in this browser.");
  }
}

// Saved views are personal browser preferences; they are intentionally not
// presented as shared server-side views.
export async function getStandardViews(companyId, moduleName) {
  return readPersonalStandardViews(companyId, moduleName);
}

export async function getDefaultStandardView(_companyId, _moduleName) {
  return {
    name: "Default",
    filters: { filter: "all", searchText: "", advancedFilters: {} },
    sort: { column: "po_number", direction: "asc" },
  };
}

export async function createStandardView(companyId, view) {
  const views = readPersonalStandardViews(companyId, view.module);
  const created = {
    ...view,
    id: `personal-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    scope: "personal",
    created_at: new Date().toISOString(),
  };
  writePersonalStandardViews(companyId, view.module, [...views, created]);
  return created;
}

export async function downloadExport(companyId, resource, _format, rows = []) {
  if (typeof window === "undefined" || typeof Blob === "undefined") {
    throw new Error("Export is available only in a browser.");
  }
  if (!Array.isArray(rows) || rows.length === 0) {
    throw new Error("There are no rows to export.");
  }
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row || {})))];
  const escapeCell = (value) => {
    const normalized = value && typeof value === "object"
      ? JSON.stringify(value)
      : String(value ?? "");
    return `"${normalized.replace(/"/g, '""')}"`;
  };
  const csv = [
    columns.map(escapeCell).join(","),
    ...rows.map((row) => columns.map((column) => escapeCell(row?.[column])).join(",")),
  ].join("\r\n");
  const blob = new Blob(["\\ufeff", csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `${String(resource || "nova-export").replace(/[^a-z0-9_-]/gi, "-")}-${String(companyId)}.csv`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
  return true;
}


function companyModulePath(companyId, module, suffix = "") {
  return `/procurement/companies/${encodeURIComponent(companyId)}/${module}${suffix}`;
}
function withQuery(path, params = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params || {})) {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  }
  const suffix = query.toString();
  return suffix ? `${path}?${suffix}` : path;
}
function salesPath(companyId, suffix = "") {
  return companyModulePath(companyId, "sales", suffix);
}
function manufacturingPath(companyId, suffix = "") {
  return companyModulePath(companyId, "manufacturing", suffix);
}
function qualityPath(companyId, suffix = "") {
  return companyModulePath(companyId, "quality", suffix);
}
function customerServicePath(companyId, suffix = "") {
  return companyModulePath(companyId, "customer-service", suffix);
}
function financePath(companyId, suffix = "") {
  return companyModulePath(companyId, "finance", suffix);
}
function fixedAssetsPath(companyId, suffix = "") {
  return companyModulePath(companyId, "fixed-assets", suffix);
}

// Sales
export async function getSalesCustomers(companyId) { return request(salesPath(companyId, "/customers")); }
export async function getSalesItems(companyId) { return request(salesPath(companyId, "/items")); }
export async function getSalesWarehouses(companyId) { return request(salesPath(companyId, "/warehouses")); }
export async function getSalesQuotations(companyId, filters = {}) { return request(withQuery(salesPath(companyId, "/quotations"), filters)); }
export async function createSalesQuotation(companyId, payload) { return postJson(salesPath(companyId, "/quotations"), payload); }
export async function salesQuotationAction(companyId, quotationId, action, payload = {}) {
  const allowed = new Set(["send", "accept", "reject", "convert-to-order"]);
  if (!allowed.has(action)) throw new Error("Unsupported quotation action.");
  return postJson(salesPath(companyId, `/quotations/${encodeURIComponent(quotationId)}/${action}`), payload);
}
export async function getSalesOrders(companyId, filters = {}) { return request(withQuery(salesPath(companyId, "/orders"), filters)); }
export async function createSalesOrder(companyId, payload) { return postJson(salesPath(companyId, "/orders"), payload); }
export async function salesOrderAction(companyId, orderId, action, payload = {}) {
  const allowed = new Set(["submit", "approve", "reject", "confirm", "cancel"]);
  if (!allowed.has(action)) throw new Error("Unsupported sales-order action.");
  return postJson(salesPath(companyId, `/orders/${encodeURIComponent(orderId)}/${action}`), payload);
}
export async function getSalesReport(companyId, filters = {}) { return request(withQuery(salesPath(companyId, "/reports/summary"), filters)); }
export async function getSalesOrderFulfillment(companyId, orderId) {
  return request(manufacturingPath(companyId, `/sales-orders/${encodeURIComponent(orderId)}/fulfillment`));
}

// Manufacturing master data and production
export async function listManufacturing(companyId, resource, filters = {}) {
  const allowed = new Set(["factories", "production-lines", "work-centers", "machines", "product-configs", "routings", "boms"]);
  if (!allowed.has(resource)) throw new Error("Unsupported manufacturing resource.");
  return request(withQuery(manufacturingPath(companyId, `/${resource}`), filters));
}
export async function createManufacturing(companyId, resource, payload) {
  const allowed = new Set(["factories", "production-lines", "work-centers", "machines", "product-configs", "routings", "boms"]);
  if (!allowed.has(resource)) throw new Error("Unsupported manufacturing resource.");
  return postJson(manufacturingPath(companyId, `/${resource}`), payload);
}
export async function updateManufacturing(companyId, resource, recordId, payload) {
  const allowed = new Set(["factories", "production-lines", "work-centers", "machines", "product-configs", "routings", "boms"]);
  if (!allowed.has(resource)) throw new Error("Unsupported manufacturing resource.");
  return patchJson(manufacturingPath(companyId, `/${resource}/${encodeURIComponent(recordId)}`), payload);
}
export async function manufacturingVersionAction(companyId, resource, recordId, action) {
  if (!["routings", "boms"].includes(resource) || !["activate", "obsolete"].includes(action)) {
    throw new Error("Unsupported manufacturing version action.");
  }
  return postJson(manufacturingPath(companyId, `/${resource}/${encodeURIComponent(recordId)}/${action}`), {});
}
export async function getBomEstimatedCost(companyId, bomId, quantity = 1) {
  return request(withQuery(manufacturingPath(companyId, `/boms/${encodeURIComponent(bomId)}/estimated-cost`), { quantity }));
}
export async function listProductionOrders(companyId, filters = {}) { return request(withQuery(manufacturingPath(companyId, "/production-orders"), filters)); }
export async function createProductionOrder(companyId, payload) { return postJson(manufacturingPath(companyId, "/production-orders"), payload); }
export async function getAutomationConfig(companyId) { return request(manufacturingPath(companyId, "/automation-config")); }
export async function saveAutomationConfig(companyId, payload) {
  return request(manufacturingPath(companyId, "/automation-config"), {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
}
export async function listProductionDemands(companyId, filters = {}) { return request(withQuery(manufacturingPath(companyId, "/production-demands"), filters)); }
export async function productionDemandAction(companyId, demandId, action, payload = {}) {
  if (!["recalculate", "approve-change"].includes(action)) throw new Error("Unsupported production-demand action.");
  return postJson(manufacturingPath(companyId, `/production-demands/${encodeURIComponent(demandId)}/${action}`), payload);
}
export async function listAutomationEvents(companyId, filters = {}) { return request(withQuery(manufacturingPath(companyId, "/automation-events"), filters)); }
export async function retryAutomationEvent(companyId, eventId) { return postJson(manufacturingPath(companyId, `/automation-events/${encodeURIComponent(eventId)}/retry`), {}); }
export async function createMrpRun(companyId, payload = {}) { return postJson(manufacturingPath(companyId, "/mrp/runs"), payload); }
export async function listMrpRuns(companyId, filters = {}) { return request(withQuery(manufacturingPath(companyId, "/mrp/runs"), filters)); }
export async function getMrpRun(companyId, runId) { return request(manufacturingPath(companyId, `/mrp/runs/${encodeURIComponent(runId)}`)); }
export async function listMrpRecommendations(companyId, filters = {}) { return request(withQuery(manufacturingPath(companyId, "/mrp/recommendations"), filters)); }
export async function mrpRecommendationAction(companyId, recommendationId, payload = {}) {
  return postJson(manufacturingPath(companyId, `/mrp/recommendations/${encodeURIComponent(recommendationId)}/action`), payload);
}
export async function getManufacturingCapacity(companyId, filters = {}) { return request(withQuery(manufacturingPath(companyId, "/capacity"), filters)); }


// Quality
export async function getQualityInspections(companyId, filters = {}) { return request(withQuery(qualityPath(companyId, "/inspections"), filters)); }
export async function createQualityInspection(companyId, payload) { return postJson(qualityPath(companyId, "/inspections"), payload); }
export async function getQualityHolds(companyId, filters = {}) { return request(withQuery(qualityPath(companyId, "/holds"), filters)); }
export async function getQualityTrends(companyId, filters = {}) { return request(withQuery(qualityPath(companyId, "/reports/trends"), filters)); }
export async function getQualityNcrs(companyId, filters = {}) { return request(withQuery(qualityPath(companyId, "/ncrs"), filters)); }

// Customer service, SLA, tickets, complaints, warranties, returns and feedback
export async function getCustomerServiceDashboard(companyId, filters = {}) { return request(withQuery(customerServicePath(companyId, "/dashboard"), filters)); }
export async function listCustomerServiceTeams(companyId, filters = {}) { return request(withQuery(customerServicePath(companyId, "/teams"), filters)); }
export async function createCustomerServiceTeam(companyId, payload) { return postJson(customerServicePath(companyId, "/teams"), payload); }
export async function listSlaPolicies(companyId, filters = {}) { return request(withQuery(customerServicePath(companyId, "/sla-policies"), filters)); }
export async function createSlaPolicy(companyId, payload) { return postJson(customerServicePath(companyId, "/sla-policies"), payload); }
export async function listSlaHolidays(companyId, policyId, filters = {}) { return request(withQuery(customerServicePath(companyId, `/sla-policies/${encodeURIComponent(policyId)}/holidays`), filters)); }
export async function createSlaHoliday(companyId, policyId, payload) { return postJson(customerServicePath(companyId, `/sla-policies/${encodeURIComponent(policyId)}/holidays`), payload); }
export async function evaluateSla(companyId, payload = {}) { return postJson(customerServicePath(companyId, "/sla/evaluate"), payload); }
export async function listServiceTickets(companyId, filters = {}) { return request(withQuery(customerServicePath(companyId, "/tickets"), filters)); }
export async function createServiceTicket(companyId, payload) { return postJson(customerServicePath(companyId, "/tickets"), payload); }
export async function updateServiceTicket(companyId, ticketId, payload) { return patchJson(customerServicePath(companyId, `/tickets/${encodeURIComponent(ticketId)}`), payload); }
export async function serviceTicketAction(companyId, ticketId, action, payload = {}) {
  const suffixes = { transition: "/transition", assign: "/assign", reopen: "/reopen", "sla/reset": "/sla/reset" };
  if (!suffixes[action]) throw new Error("Unsupported service-ticket action.");
  return postJson(customerServicePath(companyId, `/tickets/${encodeURIComponent(ticketId)}${suffixes[action]}`), payload);
}
export async function listTicketCommunications(companyId, ticketId, filters = {}) { return request(withQuery(customerServicePath(companyId, `/tickets/${encodeURIComponent(ticketId)}/communications`), filters)); }
export async function createTicketCommunication(companyId, ticketId, payload) { return postJson(customerServicePath(companyId, `/tickets/${encodeURIComponent(ticketId)}/communications`), payload); }
export async function getTicketTimeline(companyId, ticketId) { return request(customerServicePath(companyId, `/tickets/${encodeURIComponent(ticketId)}/timeline`)); }
export async function listTicketTasks(companyId, ticketId, filters = {}) { return request(withQuery(customerServicePath(companyId, `/tickets/${encodeURIComponent(ticketId)}/tasks`), filters)); }
export async function createTicketTask(companyId, ticketId, payload) { return postJson(customerServicePath(companyId, `/tickets/${encodeURIComponent(ticketId)}/tasks`), payload); }
export async function completeTicketTask(companyId, taskId, payload = {}) { return postJson(customerServicePath(companyId, `/tasks/${encodeURIComponent(taskId)}/complete`), payload); }
export async function listComplaints(companyId, filters = {}) { return request(withQuery(customerServicePath(companyId, "/complaints"), filters)); }
export async function createComplaint(companyId, payload) { return postJson(customerServicePath(companyId, "/complaints"), payload); }
export async function updateComplaint(companyId, complaintId, payload) { return patchJson(customerServicePath(companyId, `/complaints/${encodeURIComponent(complaintId)}`), payload); }
export async function complaintAction(companyId, complaintId, action, payload = {}) {
  const suffixes = {
    escalate: "/escalate", "submit-resolution": "/submit-resolution",
    "approve-resolution": "/approve-resolution", "reject-resolution": "/reject-resolution",
    "verify-closure": "/verify-closure", "approve-compensation": "/approve-compensation",
  };
  if (!suffixes[action]) throw new Error("Unsupported complaint action.");
  return postJson(customerServicePath(companyId, `/complaints/${encodeURIComponent(complaintId)}${suffixes[action]}`), payload);
}
export async function setComplaintCompensation(companyId, complaintId, payload) { return patchJson(customerServicePath(companyId, `/complaints/${encodeURIComponent(complaintId)}/compensation`), payload); }
export async function listWarranties(companyId, filters = {}) { return request(withQuery(customerServicePath(companyId, "/warranties"), filters)); }
export async function createWarranty(companyId, payload) { return postJson(customerServicePath(companyId, "/warranties"), payload); }
export async function voidWarranty(companyId, warrantyId, payload = {}) { return postJson(customerServicePath(companyId, `/warranties/${encodeURIComponent(warrantyId)}/void`), payload); }
export async function listReturnRequests(companyId, filters = {}) { return request(withQuery(customerServicePath(companyId, "/return-requests"), filters)); }
export async function createReturnRequest(companyId, payload) { return postJson(customerServicePath(companyId, "/return-requests"), payload); }
export async function returnRequestAction(companyId, requestId, action, payload = {}) {
  const allowed = new Set(["authorize", "reject", "receive", "inspect", "verify", "start-repair", "approve-replacement", "execute-return", "finance-approve-refund", "complete", "close", "cancel"]);
  if (!allowed.has(action)) throw new Error("Unsupported return-request action.");
  return postJson(customerServicePath(companyId, `/return-requests/${encodeURIComponent(requestId)}/${action}`), payload);
}
export async function listCustomerFeedback(companyId, filters = {}) { return request(withQuery(customerServicePath(companyId, "/feedback"), filters)); }
export async function createCustomerFeedback(companyId, payload) { return postJson(customerServicePath(companyId, "/feedback"), payload); }
export async function getFeedbackTrends(companyId, groupBy = "month") { return request(withQuery(customerServicePath(companyId, "/feedback/trends"), { group_by: groupBy })); }
export async function getCustomerProfile(companyId, customerId) { return request(customerServicePath(companyId, `/customers/${encodeURIComponent(customerId)}/profile`)); }

// Fixed assets and finance roll-ups
export async function getFixedAssets(companyId, filters = {}) { return request(withQuery(fixedAssetsPath(companyId), filters)); }
export async function createFixedAsset(companyId, payload) { return postJson(fixedAssetsPath(companyId), payload); }
export async function runDepreciation(companyId, payload) { return postJson(fixedAssetsPath(companyId, "/depreciation-runs"), payload); }
export async function getPayablesReceivables(companyId, filters = {}) { return request(withQuery(financePath(companyId, "/payables-receivables"), filters)); }
export async function getSupplierAdvancesOutstanding(companyId, filters = {}) { return request(withQuery(financePath(companyId, "/supplier-advances/outstanding"), filters)); }

// AUTHENTICATION

export async function requestCompanyRegistration(data) {
  return postJson("/auth/company-registration-requests", {
    company_name: data.company_name.trim(),
    legal_name: data.legal_name?.trim() || null,
    country: (data.country || "AE").toUpperCase(),
    currency: (data.currency || "AED").toUpperCase(),
    full_name: data.full_name.trim(),
    email: data.email.trim().toLowerCase(),
    phone: data.phone?.trim() || null,
    password: data.password,
  });
}

export async function approveCompanyRegistration(token) {
  return postJson("/auth/company-registration-approval", { token });
}

export async function register(data) {
  return postJson("/auth/register", {
    email: data.email.trim().toLowerCase(),
    full_name: data.full_name.trim(),
    password: data.password,
    phone: data.phone?.trim() || null,
    role: "client",
  });
}

export async function login(email, password) {
  const body = new URLSearchParams();

  body.set("username", email.trim().toLowerCase());
  body.set("password", password);

  const result = await request("/auth/login", {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: body.toString(),
  });

  if (result?.access_token) {
    saveToken(result.access_token);
  }

  return result;
}

export async function getCurrentUser() {
  return request("/auth/me");
}

async function mfaChallengeRequest(path, challengeToken, payload = {}) {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json", Authorization: `Bearer ${challengeToken}` },
    body: JSON.stringify(payload),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(formatErrorDetail(data.detail || data.message));
    error.status = response.status;
    throw error;
  }
  if (data.access_token) saveToken(data.access_token);
  return data;
}
export async function beginMfaSetup(challengeToken) {
  const response = await fetch(`${API_BASE_URL}/auth/2fa/setup`, {
    method: "POST", headers: { Authorization: `Bearer ${challengeToken}`, Accept: "application/json" },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(formatErrorDetail(data.detail || data.message));
  return data;
}
export async function verifyMfaSetup(challengeToken, code) {
  return mfaChallengeRequest("/auth/2fa/setup/verify", challengeToken, { code });
}
export async function verifyMfaLogin(challengeToken, code) {
  return mfaChallengeRequest("/auth/2fa/verify-login", challengeToken, { code });
}
export async function getMfaStatus() { return request("/auth/2fa/status"); }
export async function regenerateMfaBackupCodes(password, code) {
  return postJson("/auth/2fa/backup-codes/regenerate", { password, code });
}
export async function disableMfa(password, code) {
  return postJson("/auth/2fa/disable", { password, code });
}
export async function beginOptionalMfaSetup(password) { return postJson("/auth/2fa/self-setup", { password }); }
export async function verifyOptionalMfaSetup(code) {
  const result = await postJson("/auth/2fa/self-setup/verify", { code });
  if (result?.access_token) saveToken(result.access_token);
  return result;
}



export async function logout() {
  try {
    await request("/auth/logout", { method: "POST" });
  } finally {
    clearToken();
  }
}

export async function verifyEmail(token) {
  return postJson("/auth/verify-email", { token });
}

export async function resendVerification(email) {
  return postJson("/auth/resend-verification", {
    email: email.trim().toLowerCase(),
  });
}

export async function forgotPassword(email) {
  return postJson("/auth/forgot-password", {
    email: email.trim().toLowerCase(),
  });
}

export async function resetPassword(token, newPassword) {
  return postJson("/auth/reset-password", {
    token,
    new_password: newPassword,
  });
}

// COMPANIES

export async function getCompanies() {
  return request("/procurement/companies");
}

export async function createCompany(data) {
  return postJson("/procurement/companies", {
    name: data.name.trim(),
    legal_name: data.legal_name?.trim() || null,
    country: data.country || "AE",
    currency: data.currency || "AED",
  });
}

// EMPLOYEES

export async function getCompanyMembers(companyId) {
  return request(
    `/procurement/companies/${encodeURIComponent(companyId)}/members`
  );
}

export async function addCompanyMember(companyId, data) {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/members/invite`,
    { email: data.email.trim().toLowerCase(), role: data.role, can_approve_awards: false }
  );
}

export async function updateMemberRole(
  companyId,
  membershipId,
  role
) {
  return patchJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/members/${encodeURIComponent(membershipId)}/role`,
    { role }
  );
}

export async function deactivateMember(companyId, membershipId) {
  return patchJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/members/${encodeURIComponent(membershipId)}/deactivate`
  );
}
export async function updateMemberAwardPermission(companyId, membershipId, canApproveAwards) {
  return patchJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/members/${encodeURIComponent(membershipId)}/award-permission`,
    { can_approve_awards: Boolean(canApproveAwards) },
  );
}
export async function getMemberPermissionAudit(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/members/permission-audit`);
}

// SUPPLIERS

export async function getSuppliers(companyId, includeInactive = false) {
  const query = includeInactive ? "?include_inactive=true" : "";
  return request(
    `/procurement/companies/${encodeURIComponent(companyId)}/suppliers${query}`
  );
}

export async function updateSupplier(companyId, supplierId, data) {
  const body = {};
  const fields = ['organization_number', 'supplier_code', 'name', 'email', 'phone', 'whatsapp', 'country', 'address', 'legal_name', 'tax_registration_number', 'default_currency', 'payment_terms_days', 'bank_name', 'bank_account_holder', 'bank_iban_last4', 'bank_swift_bic', 'certification_reference', 'certification_expiry_date', 'notes'];
  for (const field of fields) {
    if (!Object.prototype.hasOwnProperty.call(data, field)) continue;
    const value = data[field];
    body[field] = typeof value === 'string' ? (value.trim() || null) : value;
  }
  if (typeof body.country === 'string') body.country = body.country.toUpperCase();
  if (typeof body.default_currency === 'string') body.default_currency = body.default_currency.toUpperCase();
  if (typeof body.bank_swift_bic === 'string') body.bank_swift_bic = body.bank_swift_bic.toUpperCase();
  return patchJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}`,
    body
  );
}

export async function reviewSupplierBankDetails(companyId, supplierId, decision) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/bank-verification`, decision);
}

export async function getSupplierDocuments(companyId, supplierId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/documents`);
}

export async function uploadSupplierDocument(companyId, supplierId, data) {
  const body = new FormData();
  body.append("document_type", data.document_type);
  if (data.expires_on) body.append("expires_on", data.expires_on);
  if (data.notes?.trim()) body.append("notes", data.notes.trim());
  body.append("file", data.file);
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/documents`, { method: "POST", body });
}

export async function getSupplierDocumentFile(companyId, supplierId, documentId) {
  const token = getToken();
  const response = await fetch(`${API_BASE_URL}/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/documents/${encodeURIComponent(documentId)}/file`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    cache: "no-store",
  });
  if (!response.ok) {
    const error = new Error("Unable to retrieve the supplier document. Please try again.");
    error.status = response.status;
    throw error;
  }
  return response.blob();
}

export async function deactivateSupplierDocument(companyId, supplierId, documentId) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/documents/${encodeURIComponent(documentId)}/deactivate`, {});
}

export async function createSupplier(companyId, data) {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/suppliers`,
    {
      supplier_code: data.supplier_code?.trim() || null,
      organization_number: data.organization_number?.trim() || null,
      name: data.name.trim(),
      country: data.country?.trim().toUpperCase() || null,
      email: data.email?.trim() || null,
      phone: data.phone?.trim() || null,
      whatsapp: data.whatsapp?.trim() || null,
      address: data.address?.trim() || null,
      legal_name: data.legal_name?.trim() || null,
      tax_registration_number: data.tax_registration_number?.trim() || null,
      default_currency: data.default_currency?.trim().toUpperCase() || null,
      payment_terms_days: data.payment_terms_days === "" || data.payment_terms_days == null ? null : Number(data.payment_terms_days),
      bank_name: data.bank_name?.trim() || null,
      bank_account_holder: data.bank_account_holder?.trim() || null,
      bank_iban_last4: data.bank_iban_last4?.trim() || null,
      bank_swift_bic: data.bank_swift_bic?.trim().toUpperCase() || null,
      certification_reference: data.certification_reference?.trim() || null,
      certification_expiry_date: data.certification_expiry_date || null,
      notes: data.notes?.trim() || null,
    }
  );
}

export async function reactivateSupplier(companyId, supplierId) {
  return patchJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/reactivate`
  );
}

export async function deactivateSupplier(companyId, supplierId) {
  return patchJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/deactivate`
  );
}

export async function getSupplierContacts(companyId, supplierId) {
  return request(
    `/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/contacts`
  );
}

export async function createSupplierContact(companyId, supplierId, data) {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/contacts`,
    {
      name: data.name.trim(),
      job_title: data.job_title?.trim() || null,
      email: data.email?.trim() || null,
      phone: data.phone?.trim() || null,
      whatsapp: data.whatsapp?.trim() || null,
      is_primary: Boolean(data.is_primary),
    }
  );
}

export async function updateSupplierContact(companyId, supplierId, contactId, data) {
  return patchJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/contacts/${encodeURIComponent(contactId)}`,
    {
      name: data.name?.trim(),
      job_title: data.job_title?.trim() || null,
      email: data.email?.trim() || null,
      phone: data.phone?.trim() || null,
      whatsapp: data.whatsapp?.trim() || null,
      is_primary: Boolean(data.is_primary),
    }
  );
}

// SUPPLIER CATEGORIES
export async function getSupplierCategories(companyId) { return request(`/procurement/companies/${encodeURIComponent(companyId)}/supplier-categories`); }
export async function createSupplierCategory(companyId, data) { return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/supplier-categories`, { name: data.name.trim(), description: data.description?.trim() || null }); }
export async function getSupplierCategoryAssignments(companyId, supplierId) { return request(`/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/categories`); }
export async function assignSupplierCategories(companyId, supplierId, categoryIds) { return request(`/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/categories`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ category_ids: categoryIds }) }); }
export async function getSuppliersInCategory(companyId, categoryId) { return request(`/procurement/companies/${encodeURIComponent(companyId)}/supplier-categories/${encodeURIComponent(categoryId)}/suppliers`); }
export async function getPurchaseApprovalPolicies(companyId) { return request(`/procurement/companies/${encodeURIComponent(companyId)}/purchase-approval-policies`); }
export async function createPurchaseApprovalPolicy(companyId, data) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/purchase-approval-policies`, {
    name: data.name.trim(),
    department: data.department?.trim() || null,
    project_name: data.project_name?.trim() || null,
    currency: String(data.currency || "AED").trim().toUpperCase(),
    min_amount: Number(data.min_amount || 0),
    max_amount: data.max_amount === "" || data.max_amount == null ? null : Number(data.max_amount),
    approval_roles: data.approval_roles,
    priority: Number(data.priority || 0),
  });
}
export async function deactivatePurchaseApprovalPolicy(companyId, policyId) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/purchase-approval-policies/${encodeURIComponent(policyId)}/deactivate`, {});
}
export async function submitPurchaseRequest(companyId, requestId) { return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/purchase-requests/${encodeURIComponent(requestId)}/submit`, {}); }
export async function approvePurchaseRequest(companyId, requestId) { return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/purchase-requests/${encodeURIComponent(requestId)}/approve`, {}); }
export async function rejectPurchaseRequest(companyId, requestId, reason) { return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/purchase-requests/${encodeURIComponent(requestId)}/reject`, { reason }); }



export async function getPurchaseOrderProjects(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/projects/purchase-order-options`);
}



export async function updateProjectMember(companyId, projectId, assignmentId, data) {
  return patchJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/projects/${encodeURIComponent(projectId)}/members/${encodeURIComponent(assignmentId)}`,
    data
  );
}

export async function assignProjectMember(companyId, projectId, data) {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/projects/${encodeURIComponent(projectId)}/members`,
    { membership_id: data.membership_id, project_role: data.project_role }
  );
}

export async function getProjectMembers(companyId, projectId) {
  return request(
    `/procurement/companies/${encodeURIComponent(companyId)}/projects/${encodeURIComponent(projectId)}/members`
  );
}

export async function getProjectCostSummary(companyId, projectId) {
  return request(
    `/procurement/companies/${encodeURIComponent(companyId)}/projects/${encodeURIComponent(projectId)}/cost-summary`
  );
}

export async function getProjectEligibleMembers(companyId, projectId) {
  return request(
    `/procurement/companies/${encodeURIComponent(companyId)}/projects/${encodeURIComponent(projectId)}/eligible-members`
  );
}

// PURCHASE REQUESTS

export async function getPurchaseRequests(
  companyId,
  requestStatus = null
) {
  const query = requestStatus
    ? `?request_status=${encodeURIComponent(requestStatus)}`
    : "";

  return request(
    `/procurement/companies/${encodeURIComponent(companyId)}/purchase-requests${query}`
  );
}

export async function createPurchaseRequest(companyId, data) {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/purchase-requests`,
    {
      department: data.department?.trim() || null,
      project_name: data.project_name?.trim() || null,
      project_id: data.project_id || null,
      description: data.description?.trim() || null,
      priority: data.priority || "normal",
      required_date: data.required_date || null,
      items: data.items.map((item) => ({
        item_description: item.item_description.trim(),
        specification: item.specification?.trim() || null,
        quantity: item.quantity,
        unit: item.unit.trim(),
        estimated_unit_price:
          item.estimated_unit_price === "" ||
          item.estimated_unit_price == null
            ? null
            : Number(item.estimated_unit_price),
        currency: item.currency || "AED",
        notes: item.notes?.trim() || null,
      })),
    }
  );
}

// REQUESTS FOR QUOTATION

export async function getRFQs(companyId, rfqStatus = null) {
  const query = rfqStatus
    ? `?rfq_status=${encodeURIComponent(rfqStatus)}`
    : "";

  return request(
    `/procurement/companies/${encodeURIComponent(companyId)}/rfqs${query}`
  );
}

export async function createRFQ(companyId, data) {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/rfqs`,
    {
      purchase_request_id: data.purchase_request_id,
      title: data.title.trim(),
      description: data.description?.trim() || null,
      project_name: data.project_name?.trim() || null,
      currency: data.currency || "AED",
      delivery_location: data.delivery_location?.trim() || null,
      delivery_terms: data.delivery_terms?.trim() || null,
      payment_terms: data.payment_terms?.trim() || null,
      closing_at: data.closing_at || null,
      supplier_ids: data.supplier_ids || [],
      supplier_category_id: data.supplier_category_id || null,
      excluded_supplier_ids: data.excluded_supplier_ids || [],
      workflow_mode: data.workflow_mode || 'manual',
      channels: data.channels || ['email'],
    }
  );
}

export async function getRFQAgentStatus(companyId, rfqId) { return request(`/procurement/companies/${encodeURIComponent(companyId)}/rfqs/${encodeURIComponent(rfqId)}/agent-status`); }
export async function getRFQCommunications(companyId, rfqId) { return request(`/procurement/companies/${encodeURIComponent(companyId)}/rfqs/${encodeURIComponent(rfqId)}/communications`); }
export async function getIntegrationReadiness(companyId) { return request(`/procurement/companies/${encodeURIComponent(companyId)}/integration-readiness`); }

export async function issueRFQ(companyId, rfqId) {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/rfqs/${encodeURIComponent(rfqId)}/issue`,
    {}
  );
}

export async function closeRFQ(companyId, rfqId) {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/rfqs/${encodeURIComponent(rfqId)}/close`,
    {}
  );
}

export async function getRFQ(companyId, rfqId) {
  return request(
    `/procurement/companies/${encodeURIComponent(companyId)}/rfqs/${encodeURIComponent(rfqId)}`
  );
}

// SUPPLIER QUOTATIONS

export async function getRFQQuotations(companyId, rfqId) {
  return request(
    `/procurement/companies/${encodeURIComponent(companyId)}` +
    `/rfqs/${encodeURIComponent(rfqId)}/quotations`
  );
}

export async function createRFQQuotation(
  companyId,
  rfqId,
  rfqSupplierId,
  data
) {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}` +
    `/rfqs/${encodeURIComponent(rfqId)}` +
    `/suppliers/${encodeURIComponent(rfqSupplierId)}/quotation`,
    data
  );
}

// Weighted quotation comparison and reusable company scoring profiles.

export async function getQuotationScoringProfiles(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/quotation-scoring-profiles`);
}
export async function createQuotationScoringProfile(companyId, data) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/quotation-scoring-profiles`, {
    name: data.name.trim(),
    weights: data.weights,
    is_default: Boolean(data.is_default),
  });
}
export async function updateQuotationScoringProfile(companyId, profileId, data) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/quotation-scoring-profiles/${encodeURIComponent(profileId)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
}
export async function setDefaultQuotationScoringProfile(companyId, profileId) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/quotation-scoring-profiles/${encodeURIComponent(profileId)}/set-default`, {});
}
export async function deleteQuotationScoringProfile(companyId, profileId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/quotation-scoring-profiles/${encodeURIComponent(profileId)}`, { method: "DELETE" });
}

export async function compareRFQQuotations(
  companyId,
  rfqId,
  data = {}
) {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}` +
    `/rfqs/${encodeURIComponent(rfqId)}/quotations/compare`,
    data
  );
}


// ACCOUNTS
export async function getAccountsInvoices(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/accounts`);
}

export async function getAccountsPayableAging(companyId, asOf) {
  const query = asOf ? `?as_of=${encodeURIComponent(asOf)}` : "";
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/aging${query}`);
}

export async function getAccountsPayableReconciliation(companyId, asOf) {
  const query = asOf ? `?as_of=${encodeURIComponent(asOf)}` : "";
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/reconciliation${query}`);
}

export async function getSupplierAccountStatement(companyId, supplierId, fromDate, toDate) {
  const params = new URLSearchParams();
  if (fromDate) params.set("from_date", fromDate);
  if (toDate) params.set("to_date", toDate);
  const query = params.toString() ? `?${params.toString()}` : "";
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/suppliers/${encodeURIComponent(supplierId)}/statement${query}`);
}

export async function uploadAccountsInvoice(companyId, data) {
  const body = new FormData();
  for (const key of ["invoice_number","supplier_id","currency","subtotal","tax_amount","total_amount","purchase_order_id","purchase_order_type"]) {
    body.append(key, data[key]);
  }
  if (data.invoice_date) body.append("invoice_date", /^\d{4}-\d{2}-\d{2}$/.test(data.invoice_date) ? `${data.invoice_date}T00:00:00` : data.invoice_date);
  if (data.lines_json) body.append("lines_json", data.lines_json);
  body.append("file", data.file);
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/accounts`, { method:"POST", body });
}

export async function reviewAccountsInvoice(companyId, invoiceId, decision, note = "") {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/${encodeURIComponent(invoiceId)}/${decision}`, { note });
}

export async function getAccountsInvoiceFile(companyId, invoiceId) {
  const token = getToken();
  const response = await fetch(`${API_BASE_URL}/procurement/companies/${encodeURIComponent(companyId)}/accounts/${encodeURIComponent(invoiceId)}/file`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!response.ok) {
    const error = new Error("Unable to retrieve the invoice file. Please try again.");
    error.status = response.status;
    throw error;
  }
  return response.blob();
}


export async function getInvoiceInstallments(companyId, invoiceId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/${encodeURIComponent(invoiceId)}/installments`);
}

export async function scheduleInvoiceInstallments(companyId, invoiceId, installments) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/${encodeURIComponent(invoiceId)}/installments`, { installments });
}

export async function recordInvoiceInstallmentPayment(companyId, invoiceId, installmentId, externalPaymentReference) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/${encodeURIComponent(invoiceId)}/installments/${encodeURIComponent(installmentId)}/record-payment`, { external_payment_reference: externalPaymentReference });
}

export async function recordInvoicePartialInstallmentPayment(companyId, invoiceId, installmentId, data) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/${encodeURIComponent(invoiceId)}/installments/${encodeURIComponent(installmentId)}/payments`, {
    amount: data.amount,
    external_payment_reference: data.external_payment_reference,
    payment_date: data.payment_date || new Date().toISOString().slice(0, 10),
    memo: data.memo || null,
  });
}

export async function prepareAccountsPartialInstallmentLedgerPayment(companyId, invoiceId, installmentId, paymentId, data) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/${encodeURIComponent(invoiceId)}/installments/${encodeURIComponent(installmentId)}/payments/${encodeURIComponent(paymentId)}/prepare-ledger-payment`, data);
}


// COMPANY EMAIL SENDER SETTINGS
export async function getEmailSenders(companyId) {
  return request("/procurement/companies/" + encodeURIComponent(companyId) + "/email-senders");
}
export async function createEmailSender(companyId, data) {
  return postJson("/procurement/companies/" + encodeURIComponent(companyId) + "/email-senders", {
    email: data.email.trim().toLowerCase(),
    sender_name: data.sender_name.trim(),
    assignment_key: data.assignment_key ? data.assignment_key.trim() : null,
  });
}
export async function verifyEmailSender(companyId, senderId) {
  return postJson("/procurement/companies/" + encodeURIComponent(companyId) + "/email-senders/" + encodeURIComponent(senderId) + "/verify", {});
}
export async function updateEmailSender(companyId, senderId, data) {
  return patchJson("/procurement/companies/" + encodeURIComponent(companyId) + "/email-senders/" + encodeURIComponent(senderId), data);
}
export async function deleteEmailSender(companyId, senderId) {
  return request("/procurement/companies/" + encodeURIComponent(companyId) + "/email-senders/" + encodeURIComponent(senderId), { method: "DELETE" });
}

export async function getEmailSenderAudit(companyId) {
  return request("/procurement/companies/" + encodeURIComponent(companyId) + "/email-sender-audit");
}


// PROCUREMENT AGENT CONTROL CENTER
export async function getAgentControl(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/agent-control`);
}
export async function getAgentReports(companyId, limit = 200, agentKey = "") {
  const query = new URLSearchParams({ limit: String(limit) });
  if (agentKey) query.set("agent_key", agentKey);
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/agent-reports?${query.toString()}`);
}
export async function updateAgentInstructions(companyId, agentKey, instructions) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/agent-instructions/${encodeURIComponent(agentKey)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ instructions }),
  });
}

export async function submitAgentTask(companyId, task, payload, language = "en") {
  const selectedLanguage = ["ar", "fr", "en"].includes(language) ? language : "en";
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/agent-tasks/${encodeURIComponent(task)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ payload: { ...payload, language: selectedLanguage } }),
  });
}


// CHEQUE REQUEST WORKFLOW
export async function getChequeRequests(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/cheque-requests`);
}
export async function createChequeRequest(companyId, data) {
  const created = await postJson(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/cheque-requests`, {
    invoice_id: data.invoice_id,
    installment_id: data.installment_id || null,
    amount: String(data.amount),
    reason: data.reason.trim(),
  });
  if (data.file) {
    const form = new FormData();
    form.append("file", data.file);
    try {
      await request(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/cheque-requests/${encodeURIComponent(created.id)}/attachment`, { method: "POST", body: form });
    } catch (error) {
      error.requestCreated = true;
      error.createdRequest = created;
      throw error;
    }
  }
  return created;
}

export async function downloadChequeRequestAttachment(companyId, requestId) {
  const headers = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(`${API_BASE_URL}/procurement/companies/${encodeURIComponent(companyId)}/accounts/cheque-requests/${encodeURIComponent(requestId)}/attachment`, { headers });
  if (!response.ok) {
    let message = "Unable to download the cheque request attachment.";
    try { const data = await response.json(); message = formatErrorDetail(data.detail || data.message); } catch {}
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return response.blob();
}

export async function uploadChequeRequestAttachment(companyId, requestId, file) {
  const form = new FormData();
  form.append("file", file);
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/cheque-requests/${encodeURIComponent(requestId)}/attachment`, { method: "POST", body: form });
}

export async function reviewChequeRequest(companyId, requestId, decision, note = "") {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/cheque-requests/${encodeURIComponent(requestId)}/${decision}`, { note });
}
export async function executeChequeRequest(companyId, requestId, chequeNumber, note = "") {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/cheque-requests/${encodeURIComponent(requestId)}/execute`, { cheque_number: chequeNumber.trim(), note });
}

export async function getChequeEligibleInvoices(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/cheque-requests/eligible-invoices`);
}


// SHARED MATERIAL CATALOG (company-scoped, server-backed)
export async function getMaterialCatalog(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/material-catalog`);
}

export async function importMaterialCatalog(companyId, payload) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/material-catalog/import`, payload);
}

export async function createMaterialCatalogItem(companyId, payload) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/material-catalog/items`, payload);
}

export async function updateMaterialCatalogItem(companyId, itemId, payload) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/material-catalog/items/${encodeURIComponent(itemId)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function deleteMaterialCatalogItem(companyId, itemId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/material-catalog/items/${encodeURIComponent(itemId)}`, {
    method: "DELETE",
  });
}

export async function updateMaterialCatalogSettings(companyId, payload) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/material-catalog/settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}


// COMPANY-SCOPED PAYMENT TERMS
export async function getCompanyPaymentTerms(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/material-catalog/payment-terms`);
}

export async function importCompanyPaymentTerms(companyId, terms) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/material-catalog/payment-terms/import`, { terms });
}

export async function createCompanyPaymentTerm(companyId, payload) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/material-catalog/payment-terms`, payload);
}

export async function updateCompanyPaymentTerm(companyId, termId, payload) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/material-catalog/payment-terms/${encodeURIComponent(termId)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function deleteCompanyPaymentTerm(companyId, termId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/material-catalog/payment-terms/${encodeURIComponent(termId)}`, { method: "DELETE" });
}


// ACCOUNT-SCOPED INTERFACE PREFERENCES
export async function getUserUIPreferences() {
  return request("/users/me/preferences");
}

export async function saveUserUIPreferences(payload) {
  return request("/users/me/preferences", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}



// AI command execution through the existing six-role procurement team.
export async function executeAgentCommand(companyId, command, agentKey, language = "ar") {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/agent-commands`,
    { command, agent_key: agentKey, language }
  );
}


 // COMPANY-CONTROLLED NOVA INFRASTRUCTURE PREFERENCES
export async function getCompanyInfrastructureProfile(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/infrastructure/profile`);
}
export async function saveCompanyInfrastructureProfile(companyId, payload) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/infrastructure/profile`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}
export async function getCompanyInfrastructureConnector(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/infrastructure/connector`);
}
export async function enrollCompanyInfrastructureConnector(companyId) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/infrastructure/connector/enroll`);
}
export async function revokeCompanyInfrastructureConnector(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/infrastructure/connector`, {
    method: "DELETE",
  });
}

export async function getCompanyInfrastructurePlans(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/infrastructure/plans`);
}
export async function createCompanyInfrastructurePlan(companyId, environmentName = "production") {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/infrastructure/plans`, {
    environment_name: environmentName,
  });
}
export async function getCompanyInfrastructurePlan(companyId, planId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/infrastructure/plans/${encodeURIComponent(planId)}`);
}
export async function getCompanyInfrastructureExecutions(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/infrastructure/executions`);
}
export async function requestCompanyInfrastructureExecution(companyId, planId, planDigest) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/infrastructure/plans/${encodeURIComponent(planId)}/executions`, {
    plan_digest: planDigest,
    acknowledge_zero_spend: true,
  });
}
export async function approveCompanyInfrastructureExecution(companyId, executionId) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/infrastructure/executions/${encodeURIComponent(executionId)}/approve`, {});
}
export async function runCompanyInfrastructureExecution(companyId, executionId) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/infrastructure/executions/${encodeURIComponent(executionId)}/run`, {});
}

// COMPANY-ISOLATED NOVA DEVELOPER
export async function getCompanyDeveloperRequests(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/developer/requests`);
}
export async function createCompanyDeveloperRequest(companyId, requestText, language = "ar") {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/requests`, {
    request_text: requestText,
    language,
  });
}
export async function approveCompanyDeveloperRequest(companyId, requestId, note = "") {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/requests/${encodeURIComponent(requestId)}/approve`, { note });
}
export async function rejectCompanyDeveloperRequest(companyId, requestId, note = "") {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/requests/${encodeURIComponent(requestId)}/reject`, { note });
}
export async function analyzeCompanyDeveloperRequest(companyId, requestId) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/requests/${encodeURIComponent(requestId)}/analyze`, {});
}
export async function buildCompanyDeveloperSandboxModule(companyId, requestId) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/requests/${encodeURIComponent(requestId)}/build-sandbox-module`, {});
}
export async function testCompanyDeveloperSandbox(companyId, requestId) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/requests/${encodeURIComponent(requestId)}/test-sandbox`, {});
}
export async function publishCompanyDeveloperSandbox(companyId, requestId) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/requests/${encodeURIComponent(requestId)}/publish-sandbox`, {});
}
export async function runCompanyDeveloperSourceTests(companyId, requestId, files) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/requests/${encodeURIComponent(requestId)}/run-source-tests`, { files });
}
export async function getCompanyDeveloperSourceTestResult(companyId, requestId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/developer/requests/${encodeURIComponent(requestId)}/source-test-result`);
}


// Company-isolated NOVA Developer modules (declarative, no arbitrary code execution).
export async function getCompanyDeveloperModules(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/developer/modules`);
}
export async function createCompanyDeveloperModule(companyId, payload) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/modules`, payload);
}
export async function archiveCompanyDeveloperModule(companyId, moduleId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/developer/modules/${encodeURIComponent(moduleId)}`, { method: "DELETE" });
}
export async function getCompanyDeveloperRecords(companyId, moduleId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/developer/modules/${encodeURIComponent(moduleId)}/records`);
}
export async function createCompanyDeveloperRecord(companyId, moduleId, data) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/modules/${encodeURIComponent(moduleId)}/records`, { data });
}
export async function updateCompanyDeveloperRecord(companyId, moduleId, recordId, data) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/developer/modules/${encodeURIComponent(moduleId)}/records/${encodeURIComponent(recordId)}`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ data }),
  });
}
export async function deleteCompanyDeveloperRecord(companyId, moduleId, recordId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/developer/modules/${encodeURIComponent(moduleId)}/records/${encodeURIComponent(recordId)}`, { method: "DELETE" });
}
export async function decideCompanyLeaveRequest(companyId, moduleId, recordId, decision, note = "") {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/modules/${encodeURIComponent(moduleId)}/records/${encodeURIComponent(recordId)}/leave-decision`, { decision, note });
}
export async function decideCompanyPayrollRecord(companyId, moduleId, recordId, decision, note = "") {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/modules/${encodeURIComponent(moduleId)}/records/${encodeURIComponent(recordId)}/payroll-decision`, { decision, note });
}
export async function createCompanyBiometricDevice(companyId, moduleId, deviceName) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/developer/modules/${encodeURIComponent(moduleId)}/attendance/devices`, { device_name: deviceName });
}
export async function getCompanyBiometricDevices(companyId, moduleId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/developer/modules/${encodeURIComponent(moduleId)}/attendance/devices`);
}
export async function revokeCompanyBiometricDevice(companyId, moduleId, deviceId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/developer/modules/${encodeURIComponent(moduleId)}/attendance/devices/${encodeURIComponent(deviceId)}`, { method: "DELETE" });
}


// Company-isolated Copilot
export async function refreshCompanyCopilotKnowledge(companyId) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/copilot/refresh`, {});
}
export async function getCompanyCopilotKnowledge(companyId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/copilot/knowledge`);
}
export async function chatWithCompanyCopilot(companyId, message, conversationId = null, language = "ar") {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/copilot/chat`, {
    message, conversation_id: conversationId, language,
  });
}

 
// Platform owner: delegated administrator management
export async function getPlatformAdminPermissions() { return request("/platform-admin/permissions"); }
export async function getPlatformAdministrators() { return request("/platform-admin/administrators"); }
export async function grantPlatformAdministrator(email, scopes) { return postJson("/platform-admin/administrators", { email, scopes }); }
export async function revokePlatformAdministrator(id) { return request(`/platform-admin/administrators/${encodeURIComponent(id)}`, { method: "DELETE" }); }


// Platform owner: company registration review queue.
export async function getPlatformCompanyRegistrationRequests() {
  return request("/platform-admin/company-registration-requests");
}
export async function decidePlatformCompanyRegistration(companyId, decision, reason = "") {
  return postJson(`/platform-admin/company-registration-requests/${encodeURIComponent(companyId)}/decision`, { decision, reason });
}


// GENERAL LEDGER
const ledgerPath = (companyId, suffix = "") =>
  `/procurement/companies/${encodeURIComponent(companyId)}/ledger${suffix}`;

export async function getLedgerAccounts(companyId) {
  return request(ledgerPath(companyId, "/accounts"));
}
export async function createLedgerAccount(companyId, payload) {
  return postJson(ledgerPath(companyId, "/accounts"), payload);
}
export async function getLedgerPeriods(companyId) {
  return request(ledgerPath(companyId, "/periods"));
}
export async function createLedgerPeriod(companyId, payload) {
  return postJson(ledgerPath(companyId, "/periods"), payload);
}
export async function closeLedgerPeriod(companyId, periodId) {
  return postJson(ledgerPath(companyId, `/periods/${encodeURIComponent(periodId)}/close`), {});
}
export async function prepareLedgerYearEnd(companyId, payload) {
  return postJson(ledgerPath(companyId, "/year-end/prepare"), payload);
}
export async function finalizeLedgerYearEnd(companyId, payload) {
  return postJson(ledgerPath(companyId, "/year-end/finalize"), payload);
}
export async function getPendingInventoryJournals(companyId, limit = 100, offset = 0) {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  return request(ledgerPath(companyId, `/inventory/pending-journals?${params.toString()}`));
}
export async function preparePendingInventoryJournals(companyId, periodId) {
  return postJson(ledgerPath(companyId, "/inventory/pending-journals/prepare"), { period_id: periodId });
}
export async function getLedgerEntries(companyId, status = "") {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return request(ledgerPath(companyId, `/entries${query}`));
}
export async function createLedgerEntry(companyId, payload) {
  return postJson(ledgerPath(companyId, "/entries"), payload);
}
export async function postLedgerEntry(companyId, entryId) {
  return postJson(ledgerPath(companyId, `/entries/${encodeURIComponent(entryId)}/post`), {});
}
export async function getLedgerTrialBalance(companyId, fromDate = "", toDate = "") {
  const params = new URLSearchParams();
  if (fromDate) params.set("from_date", fromDate);
  if (toDate) params.set("to_date", toDate);
  const query = params.toString() ? `?${params.toString()}` : "";
  return request(ledgerPath(companyId, `/trial-balance${query}`));
}
export async function getLedgerAccountStatement(companyId, accountId, fromDate = "", toDate = "") {
  const params = new URLSearchParams();
  if (fromDate) params.set("from_date", fromDate);
  if (toDate) params.set("to_date", toDate);
  const query = params.toString() ? `?${params.toString()}` : "";
  return request(ledgerPath(companyId, `/accounts/${encodeURIComponent(accountId)}/ledger${query}`));
}

export async function getLedgerProfitAndLoss(companyId, fromDate, toDate) {
  const params = new URLSearchParams({ from_date: fromDate, to_date: toDate });
  return request(ledgerPath(companyId, `/profit-and-loss?${params.toString()}`));
}
export async function getLedgerBalanceSheet(companyId, asOf) {
  const params = new URLSearchParams({ as_of: asOf });
  return request(ledgerPath(companyId, `/balance-sheet?${params.toString()}`));
}

export async function getAccountsInvoiceLines(companyId, invoiceId) {
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/${encodeURIComponent(invoiceId)}/lines`);
}
export async function prepareAccountsInvoiceLedgerPosting(companyId, invoiceId, payload) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/${encodeURIComponent(invoiceId)}/prepare-ledger-posting`, payload);
}
export async function previewAccountsInvoiceInventoryTaxReplay(companyId, invoiceId, invoiceLineId, payload) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/invoices/${encodeURIComponent(invoiceId)}/lines/${encodeURIComponent(invoiceLineId)}/inventory-tax-replay-preview`, payload);
}

export async function deleteLedgerDraftEntry(companyId, entryId) {
  return request(ledgerPath(companyId, `/entries/${encodeURIComponent(entryId)}`), { method: "DELETE" });
}
export async function reverseLedgerEntry(companyId, entryId, payload) {
  return postJson(ledgerPath(companyId, `/entries/${encodeURIComponent(entryId)}/reverse`), payload);
}

export async function prepareAccountsInstallmentLedgerPayment(companyId, invoiceId, installmentId, payload) {
  return postJson(`/procurement/companies/${encodeURIComponent(companyId)}/accounts/${encodeURIComponent(invoiceId)}/installments/${encodeURIComponent(installmentId)}/prepare-ledger-payment`, payload);
}


// ACCOUNTS RECEIVABLE
const arPath = (companyId, suffix = "") => `/procurement/companies/${encodeURIComponent(companyId)}/receivables${suffix}`;
export async function getARCustomers(companyId) { return request(arPath(companyId, "/customers")); }
export async function createARCustomer(companyId, payload) { return postJson(arPath(companyId, "/customers"), payload); }
export async function getARInvoices(companyId) { return request(arPath(companyId, "/invoices")); }
export async function createARInvoice(companyId, payload) { return postJson(arPath(companyId, "/invoices"), payload); }
export async function issueARInvoice(companyId, invoiceId) { return postJson(arPath(companyId, `/invoices/${encodeURIComponent(invoiceId)}/issue`), {}); }
export async function getARCreditNotes(companyId) { return request(arPath(companyId, "/credit-notes")); }
export async function createARCreditNote(companyId, payload) { return postJson(arPath(companyId, "/credit-notes"), payload); }
export async function issueARCreditNote(companyId, creditNoteId) { return postJson(arPath(companyId, `/credit-notes/${encodeURIComponent(creditNoteId)}/issue`), {}); }
export async function voidARCreditNote(companyId, creditNoteId, reason) { return postJson(arPath(companyId, `/credit-notes/${encodeURIComponent(creditNoteId)}/void`), { reason }); }
export async function getARPayments(companyId) { return request(arPath(companyId, "/payments")); }
export async function createARPayment(companyId, payload) { return postJson(arPath(companyId, "/payments"), payload); }
export async function getARAging(companyId, asOf) { return request(arPath(companyId, `/aging${asOf ? `?as_of=${encodeURIComponent(asOf)}` : ""}`)); }
export async function getARReconciliation(companyId, asOf) { return request(arPath(companyId, `/reconciliation${asOf ? `?as_of=${encodeURIComponent(asOf)}` : ""}`)); }
export async function getARCustomerStatement(companyId, customerId, fromDate, toDate) {
  const params = new URLSearchParams();
  if (fromDate) params.set("from_date", fromDate);
  if (toDate) params.set("to_date", toDate);
  const query = params.toString();
  return request(arPath(companyId, `/customers/${encodeURIComponent(customerId)}/statement${query ? `?${query}` : ""}`));
}


// BANK ACCOUNTS AND RECONCILIATION
const bankingPath = (companyId, suffix = "") => `/procurement/companies/${encodeURIComponent(companyId)}/banking${suffix}`;
export async function getBankAccounts(companyId) { return request(bankingPath(companyId, "/accounts")); }
export async function prepareBankTransfer(companyId, payload) { return postJson(bankingPath(companyId, "/transfers/prepare"), payload); }
export async function createBankAccount(companyId, payload) { return postJson(bankingPath(companyId, "/accounts"), payload); }
export async function getBankStatements(companyId) { return request(bankingPath(companyId, "/statements")); }
export async function createBankStatement(companyId, payload) { return postJson(bankingPath(companyId, "/statements"), payload); }
export async function getBankStatement(companyId, statementId) { return request(bankingPath(companyId, `/statements/${encodeURIComponent(statementId)}`)); }
export async function getBankMatchCandidates(companyId, statementId) { return request(bankingPath(companyId, `/statements/${encodeURIComponent(statementId)}/candidates`)); }
export async function autoMatchBankStatement(companyId, statementId) { return postJson(bankingPath(companyId, `/statements/${encodeURIComponent(statementId)}/auto-match`), {}); }
export async function matchBankStatementLine(companyId, statementId, lineId, journalLineId) { return postJson(bankingPath(companyId, `/statements/${encodeURIComponent(statementId)}/lines/${encodeURIComponent(lineId)}/match`), { journal_line_id: journalLineId }); }
export async function unmatchBankStatementLine(companyId, statementId, lineId) { return postJson(bankingPath(companyId, `/statements/${encodeURIComponent(statementId)}/lines/${encodeURIComponent(lineId)}/unmatch`), {}); }
export async function prepareBankStatementLineJournal(companyId, statementId, lineId, payload) { return postJson(bankingPath(companyId, `/statements/${encodeURIComponent(statementId)}/lines/${encodeURIComponent(lineId)}/prepare-journal`), payload); }
export async function reconcileBankStatement(companyId, statementId) { return postJson(bankingPath(companyId, `/statements/${encodeURIComponent(statementId)}/reconcile`), {}); }
export async function importBankStatementFile(companyId, data) {
  const form = new FormData();
  for (const key of ["bank_account_id","statement_number","period_start","period_end","opening_balance","closing_balance"]) {
    form.append(key, data[key]);
  }
  form.append("file", data.file);
  const name = (data.file?.name || "").toLowerCase();
  const suffix = name.endsWith(".ofx") ? "ofx"
    : (name.endsWith(".sta") || name.endsWith(".mt940") || name.endsWith(".940")) ? "mt940"
    : "csv";
  return request(bankingPath(companyId, `/statements/import-${suffix}`), { method: "POST", body: form });
}

const bankFxPath = (companyId, suffix = "") => `/procurement/companies/${encodeURIComponent(companyId)}/banking/fx-revaluations${suffix}`;
export async function getBankFXRevaluations(companyId) { return request(bankFxPath(companyId)); }
export async function previewBankFXRevaluation(companyId, payload) { return postJson(bankFxPath(companyId, "/preview"), payload); }
export async function prepareBankFXRevaluation(companyId, payload) { return postJson(bankFxPath(companyId), payload); }
export async function postBankFXRevaluation(companyId, revaluationId) { return postJson(bankFxPath(companyId, `/${encodeURIComponent(revaluationId)}/post`), {}); }
export async function voidBankFXRevaluation(companyId, revaluationId, reason) { return postJson(bankFxPath(companyId, `/${encodeURIComponent(revaluationId)}/void`), { reason }); }
export async function reverseBankFXRevaluation(companyId, revaluationId, periodId, reversalDate) {
  const query = `?period_id=${encodeURIComponent(periodId)}&reversal_date=${encodeURIComponent(reversalDate)}`;
  return postJson(bankFxPath(companyId, `/${encodeURIComponent(revaluationId)}/reverse`) + query, {});
}


// PAYROLL AND EMPLOYEE EXPENSES
const peopleFinancePath = (companyId, suffix = "") => `/procurement/companies/${encodeURIComponent(companyId)}/people-finance${suffix}`;
export async function getHRProfiles(companyId) { return request(`/procurement/companies/${encodeURIComponent(companyId)}/hr/employees`); }
export async function getPayrollCompensations(companyId) { return request(peopleFinancePath(companyId, "/compensations")); }
export async function savePayrollCompensation(companyId, payload) { return postJson(peopleFinancePath(companyId, "/compensations"), payload); }
export async function getPayrollRuns(companyId) { return request(peopleFinancePath(companyId, "/payroll-runs")); }
export async function createPayrollRun(companyId, payload) { return postJson(peopleFinancePath(companyId, "/payroll-runs"), payload); }
export async function approvePayrollRun(companyId, runId) { return postJson(peopleFinancePath(companyId, `/payroll-runs/${encodeURIComponent(runId)}/approve`), {}); }
export async function preparePayrollJournal(companyId, runId, periodId) { return postJson(peopleFinancePath(companyId, `/payroll-runs/${encodeURIComponent(runId)}/prepare-journal`), { period_id: periodId }); }
export async function getExpenseClaims(companyId) { return request(peopleFinancePath(companyId, "/expense-claims")); }
export async function createExpenseClaim(companyId, payload) { return postJson(peopleFinancePath(companyId, "/expense-claims"), payload); }
export async function decideExpenseClaim(companyId, claimId, payload) { return postJson(peopleFinancePath(companyId, `/expense-claims/${encodeURIComponent(claimId)}/decision`), payload); }
export async function prepareExpenseClaimJournal(companyId, claimId, periodId) { return postJson(peopleFinancePath(companyId, `/expense-claims/${encodeURIComponent(claimId)}/prepare-journal`), { period_id: periodId }); }

// LEGACY OPENING TRIAL BALANCE
const openingBalancePath = (companyId, suffix = "") =>
  `/procurement/companies/${encodeURIComponent(companyId)}/opening-balances${suffix}`;
export async function getOpeningBalances(companyId) {
  return request(openingBalancePath(companyId));
}
export async function createOpeningBalances(companyId, payload) {
  return postJson(openingBalancePath(companyId), payload);
}

// CONTROLLED OPENING BALANCE BATCHES
const openingBatchPath = (companyId, suffix = "") =>
  `/procurement/companies/${encodeURIComponent(companyId)}/opening-balance-batches${suffix}`;
export async function getOpeningBalanceBatches(companyId) {
  return request(openingBatchPath(companyId));
}
export async function createOpeningBalanceBatch(companyId, payload) {
  return postJson(openingBatchPath(companyId), payload);
}
export async function updateOpeningBalanceBatch(companyId, batchId, payload) { return request(openingBatchPath(companyId, `/${encodeURIComponent(batchId)}`), { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }); }
export async function voidOpeningBalanceBatch(companyId, batchId, reason) { return postJson(openingBatchPath(companyId, `/${encodeURIComponent(batchId)}/void`), { reason }); }
export async function approveOpeningBalanceBatch(companyId, batchId) {
  return postJson(openingBatchPath(companyId, `/${encodeURIComponent(batchId)}/approve`), {});
}
export async function prepareOpeningBalanceBatchJournal(companyId, batchId, periodId) {
  return postJson(openingBatchPath(companyId, `/${encodeURIComponent(batchId)}/prepare-journal`), { period_id: periodId });
}

// YEAR-END CLOSE AND TAX SUMMARY
export async function prepareYearEndClose(companyId, payload) {
  return postJson(ledgerPath(companyId, "/year-end/prepare"), payload);
}
export async function finalizeYearEnd(companyId, payload) {
  return postJson(ledgerPath(companyId, "/year-end/finalize"), payload);
}
export async function getTaxSummary(companyId, fromDate, toDate) {
  const params = new URLSearchParams({ from_date: fromDate, to_date: toDate });
  return request(ledgerPath(companyId, `/tax-summary?${params.toString()}`));
}




// GENERIC TAX CONFIGURATION
const taxPath = (companyId, suffix = "") => `/procurement/companies/${encodeURIComponent(companyId)}/tax${suffix}`;
export async function getTaxConfiguration(companyId) { return request(taxPath(companyId, "/configuration")); }
export async function saveTaxProfile(companyId, data) { return request(taxPath(companyId, "/profile"), { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }); }
export async function createTaxCode(companyId, data) { return postJson(taxPath(companyId, "/codes"), data); }
export async function createTaxRule(companyId, data) { return postJson(taxPath(companyId, "/rules"), data); }
export async function activateTaxRule(companyId, ruleId) { return postJson(taxPath(companyId, `/rules/${encodeURIComponent(ruleId)}/activate`)); }
export async function updateTaxCodeAccounts(companyId, codeId, data) { return request(taxPath(companyId, `/codes/${encodeURIComponent(codeId)}/accounts`), { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }); }
export async function getTaxAudit(companyId) { return request(taxPath(companyId, "/audit")); }
export async function getAPTaxReconciliation(companyId) { return request(taxPath(companyId, "/reconciliation/ap")); }
export async function getTaxReturns(companyId) { return request(taxPath(companyId, "/returns")); }
export async function createTaxReturnDraft(companyId, data) { return postJson(taxPath(companyId, "/returns/draft"), data); }
export async function updateTaxReturnAdjustments(companyId, returnId, data) { return request(taxPath(companyId, `/returns/${encodeURIComponent(returnId)}/adjustments`), { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }); }
export async function reviewTaxReturn(companyId, returnId) { return postJson(taxPath(companyId, `/returns/${encodeURIComponent(returnId)}/review`)); }
export async function approveTaxReturn(companyId, returnId) { return postJson(taxPath(companyId, `/returns/${encodeURIComponent(returnId)}/approve`)); }
export async function voidTaxReturn(companyId, returnId) { return postJson(taxPath(companyId, `/returns/${encodeURIComponent(returnId)}/void`)); }
export async function exportTaxReturn(companyId, returnId) { return request(taxPath(companyId, `/returns/${encodeURIComponent(returnId)}/export`)); }

export async function previewTax(companyId, data) { return postJson(taxPath(companyId, "/calculate"), data); }


// ACCOUNTING AI AUDIT
const accountingAIAuditPath = (companyId, suffix = "") =>
  `/procurement/companies/${encodeURIComponent(companyId)}/accounting-ai${suffix}`;
export async function getAccountingAIAuditFindings(companyId, status = "open") {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return request(accountingAIAuditPath(companyId, `/findings${query}`));
}
export async function runAccountingAIAudit(companyId, language = "en") {
  return postJson(accountingAIAuditPath(companyId, `/runs?language=${encodeURIComponent(language)}`), {});
}
export async function updateAccountingAIAuditFinding(companyId, findingId, payload) {
  return request(accountingAIAuditPath(companyId, `/findings/${encodeURIComponent(findingId)}`), {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
}

export async function getAccountingAIAgentReports(companyId) {
  return request(accountingAIAuditPath(companyId, "/agent-reports"));
}
export async function requestAccountingAIAgentAssessment(companyId, language = "ar") {
  return postJson(accountingAIAuditPath(companyId, "/agent-reports"), { language });
}


// Enterprise productivity favorites used by the company workspace.
const productivityPath = (companyId, suffix = "") => `/procurement/companies/${encodeURIComponent(companyId)}${suffix}`;
export async function getFavorites(companyId) { return request(productivityPath(companyId, "/favorites")); }
export async function addFavorite(companyId, payload) { return postJson(productivityPath(companyId, "/favorites"), payload); }
export async function removeFavorite(companyId, favoriteId) { return request(productivityPath(companyId, `/favorites/${encodeURIComponent(favoriteId)}`), { method: "DELETE" }); }


// Restored enterprise module API bindings from the complete NOVA frontend.
function putJson(path, body = {}) {
  return request(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// AUTHENTICATION

const projectsPath = (companyId, suffix = "") => `/procurement/companies/${encodeURIComponent(companyId)}/projects${suffix}`;

const platformPath = (companyId, suffix = "") => `/procurement/companies/${encodeURIComponent(companyId)}${suffix}`;

const seg = encodeURIComponent;

// Master data: factories, production-lines, work-centers, machines,
// product-configs, routings, boms share list/create/get/patch shapes.

const companyPath = (companyId, suffix = "") => `/procurement/companies/${encodeURIComponent(companyId)}${suffix}`;

export async function acceptCompanyInvite(companyId, token) {
  return postJson(`/procurement/companies/${companyId}/members/invite/accept`, { token });
}

export async function declineCompanyInvite(companyId, token) {
  return postJson(`/procurement/companies/${companyId}/members/invite/decline`, { token });
}

export async function resendMemberInvite(companyId, membershipId) {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/members/${encodeURIComponent(membershipId)}/invite/resend`,
    {}
  );
}

export async function revokeMemberInvite(companyId, membershipId) {
  return postJson(
    `/procurement/companies/${encodeURIComponent(companyId)}/members/${encodeURIComponent(membershipId)}/invite/revoke`,
    {}
  );
}

export async function getProjectsDashboard(companyId) { return request(projectsPath(companyId, "/dashboard")); }

export async function getProjectDetail(companyId, projectId) {
  return request(projectsPath(companyId, `/${encodeURIComponent(projectId)}`));
}

export async function getCostCenters(companyId) { return request(projectsPath(companyId, "/cost-centers")); }

export async function createCostCenter(companyId, payload) { return postJson(projectsPath(companyId, "/cost-centers"), payload); }

export async function getSupplierPurchaseHistory(companyId, supplierId, projectId = null) {
  const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  return request(`/procurement/companies/${encodeURIComponent(companyId)}/suppliers/${encodeURIComponent(supplierId)}/purchase-history${query}`);
}

// FINANCE + FIXED ASSETS (enterprise batch 5)

export async function getSupplierAdvances(companyId) { return request(financePath(companyId, "/supplier-advances")); }

export async function createSupplierAdvance(companyId, payload) { return postJson(financePath(companyId, "/supplier-advances"), payload); }

export async function applySupplierAdvance(companyId, advanceId, payload) {
  return postJson(financePath(companyId, `/supplier-advances/${encodeURIComponent(advanceId)}/apply`), payload);
}

export async function capitalizeFixedAsset(companyId, payload) { return postJson(fixedAssetsPath(companyId, "/capitalize"), payload); }

export async function fixedAssetAction(companyId, assetId, action, payload = {}) {
  return postJson(fixedAssetsPath(companyId, `/${encodeURIComponent(assetId)}/${action}`), payload);
}

export async function getFixedAssetOperators(companyId) { return request(fixedAssetsPath(companyId, "/operators")); }
export async function getUpcomingFixedAssetMaintenance(companyId, days = 30) { return request(withQuery(fixedAssetsPath(companyId, "/maintenance/upcoming"), { days })); }
export async function getTelematicsProviders(companyId) { return request(fixedAssetsPath(companyId, "/telematics/providers")); }
export async function getFixedAssetEvents(companyId, assetId) { return request(fixedAssetsPath(companyId, `/${encodeURIComponent(assetId)}/events`)); }
export async function getFixedAssetMaintenance(companyId, assetId) { return request(fixedAssetsPath(companyId, `/${encodeURIComponent(assetId)}/maintenance`)); }
export async function getFixedAssetUsage(companyId, assetId) { return request(fixedAssetsPath(companyId, `/${encodeURIComponent(assetId)}/usage`)); }
export async function createFixedAssetUsage(companyId, assetId, payload) { return postJson(fixedAssetsPath(companyId, `/${encodeURIComponent(assetId)}/usage`), payload); }
export async function createFixedAssetMaintenance(companyId, assetId, payload) { return postJson(fixedAssetsPath(companyId, `/${encodeURIComponent(assetId)}/maintenance`), payload); }
export async function getFixedAssetDocuments(companyId, assetId) { return request(fixedAssetsPath(companyId, `/${encodeURIComponent(assetId)}/documents`)); }
export async function createFixedAssetDocument(companyId, assetId, payload) { return postJson(fixedAssetsPath(companyId, `/${encodeURIComponent(assetId)}/documents`), payload); }

// QUALITY (enterprise batch 6)

export async function getSupportTickets(companyId) { return request(platformPath(companyId, "/support/tickets")); }

export async function createSupportTicket(companyId, payload) { return postJson(platformPath(companyId, "/support/tickets"), payload); }

export async function getDeveloperSection(companyId) { return request(platformPath(companyId, "/platform/developer")); }

export async function getEmailConnections(companyId) { return request(platformPath(companyId, "/integrations/email")); }

export async function connectEmailProvider(companyId, provider) {
  return postJson(platformPath(companyId, `/integrations/email/${encodeURIComponent(provider)}/connect`), {});
}

export async function createCompanyExport(companyId) { return postJson(platformPath(companyId, "/platform/export"), {}); }

// MANUFACTURING (batches M1-M3) + CUSTOMER SERVICE (batch M4, M5 UI).
// Role gates live in services/operationsPaths.js; the server enforces
// the same matrix and router role tuples regardless of this client.

export async function getProductionOrder(companyId, orderId) {
  return request(manufacturingPath(companyId, `/production-orders/${seg(orderId)}`));
}

export async function updateProductionOrder(companyId, orderId, payload) {
  return patchJson(manufacturingPath(companyId, `/production-orders/${seg(orderId)}`), payload);
}

export async function productionOrderAction(companyId, orderId, action, payload = {}) {
  return postJson(
    manufacturingPath(companyId, `/production-orders/${seg(orderId)}/${action}`), payload);
}

export async function listMaterialTransactions(companyId, orderId) {
  return request(manufacturingPath(
    companyId, `/production-orders/${seg(orderId)}/material-transactions`));
}

export async function createMaterialTransaction(companyId, orderId, payload) {
  return postJson(manufacturingPath(
    companyId, `/production-orders/${seg(orderId)}/material-transactions`), payload);
}

export async function productionOperationAction(companyId, orderId, operationId, action, payload = {}) {
  return postJson(manufacturingPath(
    companyId,
    `/production-orders/${seg(orderId)}/operations/${seg(operationId)}/${action}`), payload);
}

export async function listProductionTimeEntries(companyId, orderId) {
  return request(manufacturingPath(
    companyId, `/production-orders/${seg(orderId)}/time-entries`));
}

export async function createProductionTimeEntry(companyId, orderId, operationId, payload) {
  return postJson(manufacturingPath(
    companyId,
    `/production-orders/${seg(orderId)}/operations/${seg(operationId)}/time-entries`), payload);
}

export async function listFinishedGoodsReceipts(companyId, orderId) {
  return request(manufacturingPath(
    companyId, `/production-orders/${seg(orderId)}/finished-goods-receipts`));
}

export async function createFinishedGoodsReceipt(companyId, orderId, payload) {
  return postJson(manufacturingPath(
    companyId, `/production-orders/${seg(orderId)}/finished-goods-receipts`), payload);
}

export async function getProductionOrderCosting(companyId, orderId) {
  return request(manufacturingPath(
    companyId, `/production-orders/${seg(orderId)}/costing`));
}

export async function postProductionAccounting(companyId, orderId) {
  return postJson(manufacturingPath(
    companyId, `/production-orders/${seg(orderId)}/accounting/post`), {});
}

export async function processSalesOrderAutomation(companyId, salesOrderId, payload = {}) {
  return postJson(manufacturingPath(
    companyId, `/sales-orders/${seg(salesOrderId)}/process-automation`), payload);
}

export async function getServiceTicket(companyId, ticketId) {
  return request(customerServicePath(companyId, `/tickets/${seg(ticketId)}`));
}

export async function getReturnRequest(companyId, requestId) {
  return request(customerServicePath(companyId, `/return-requests/${seg(requestId)}`));
}

export async function getAuditEvents(companyId) { return request(companyPath(companyId, "/audit-events")); }

export async function getSignatories(companyId) { return request(companyPath(companyId, "/signatories")); }

export async function createSignatory(companyId, payload) { return postJson(companyPath(companyId, "/signatories"), payload); }

export async function getDocumentSignatures(companyId) { return request(companyPath(companyId, "/document-signatures")); }

export async function getUnitsOfMeasure(companyId) { return request(companyPath(companyId, "/units-of-measure")); }

export async function convertUnit(companyId, payload) { return postJson(companyPath(companyId, "/units-of-measure/convert"), payload); }

export async function getQualityCertificates(companyId) { return request(companyPath(companyId, "/quality/certificates")); }

export async function getSalesReplenishments(companyId) { return request(companyPath(companyId, "/sales/replenishments")); }

export async function lookupPurchaseOrder(companyId, poNumber) { return request(companyPath(companyId, `/purchase-order-lookup/${encodeURIComponent(poNumber)}`)); }

export async function receivePurchaseOrderByNumber(companyId, payload) { return postJson(companyPath(companyId, "/purchase-orders/receive-by-number"), payload); }

export async function changePassword(currentPassword, newPassword) { return postJson("/auth/change-password", { current_password: currentPassword, new_password: newPassword }); }

export async function getProjects(companyId) { return request(projectsPath(companyId)); }

export async function createProject(companyId, payload) {
  return postJson(projectsPath(companyId), payload);
}

export async function updateProject(companyId, projectId, payload) {
  return patchJson(projectsPath(companyId, `/${encodeURIComponent(projectId)}`), payload);
}



// ELECTRONIC INVOICING — company-scoped mode configuration
const eInvoicingPath = (companyId, suffix = "") => `/procurement/companies/${encodeURIComponent(companyId)}/e-invoicing${suffix}`;
export async function getEInvoicingProviders(companyId) {
  return request(eInvoicingPath(companyId, "/providers"));
}
export async function getEInvoicingSettings(companyId) {
  return request(eInvoicingPath(companyId, "/settings"));
}
export async function updateEInvoicingSettings(companyId, payload) {
  return request(eInvoicingPath(companyId, "/settings"), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}
