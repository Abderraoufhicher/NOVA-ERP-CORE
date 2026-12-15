// Project Management API client (Batch 4). Every method maps to a real
// backend endpoint in enterprise_projects / project_management /
// project_material_requests / project_finance. No mock data anywhere.
import { API_BASE_URL, getToken } from "./api";

const API_TIMEOUT_MS = 30000;
async function fetchWithTimeout(url, options = {}, timeoutMs = API_TIMEOUT_MS) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } finally {
    clearTimeout(timer);
  }
}
import { apiErrorMessage } from "./apiErrors.js";
import { buildQuery } from "./operationsPaths.js";

const enc = encodeURIComponent;
const projectsPath = (companyId, suffix = "") =>
  `/procurement/companies/${enc(companyId)}/projects${suffix}`;
const projectPath = (companyId, projectId, suffix = "") =>
  projectsPath(companyId, `/${enc(projectId)}${suffix}`);

function formatDetail(detail) {
  if (!detail) return null;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((item) => {
      if (typeof item === "string") return item;
      const location = Array.isArray(item?.loc)
        ? item.loc.filter((part) => part !== "body").join(" → ") : "";
      const message = item?.msg || "Invalid value";
      return location ? `${location}: ${message}` : message;
    }).join(" | ");
  }
  return detail.message || detail.msg || null;
}

async function request(path, options = {}) {
  const headers = { Accept: "application/json", ...(options.headers || {}) };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  let response;
  try {
    response = await fetchWithTimeout(`${API_BASE_URL}${path}`, {
      ...options, headers,
    });
  } catch (error) {
    const kind = error.name === "AbortError" ? "timeout" : "network";
    const wrapped = new Error(apiErrorMessage({ kind }));
    wrapped.kind = kind;
    throw wrapped;
  }
  if (options.blob) {
    if (!response.ok) {
      const error = new Error(`Download failed (HTTP ${response.status})`);
      error.status = response.status;
      throw error;
    }
    return response.blob();
  }
  const contentType = response.headers.get("content-type") || "";
  let data = null;
  try {
    const text = await response.text();
    data = contentType.includes("application/json") && text
      ? JSON.parse(text) : text;
  } catch { data = null; }
  if (!response.ok) {
    const detail = formatDetail(
      data && typeof data === "object" ? data.detail || data.message : data);
    // Keep the server's precise reason (422 guards, 409 conflicts);
    // only fall back to the generic distinct messages without one.
    const message = detail
      || apiErrorMessage({ status: response.status })
      || `Request failed (HTTP ${response.status})`;
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return data;
}

const postJson = (path, body = {}) => request(path, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});
const patchJson = (path, body = {}) => request(path, {
  method: "PATCH",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});
const putJson = (path, body = {}) => request(path, {
  method: "PUT",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});
const del = (path) => request(path, { method: "DELETE" });

// ---------------------------------------------------------- project core
export const listProjects = (companyId, params = {}) =>
  request(projectsPath(companyId, buildQuery(params)));
export const getProjectsDashboard = (companyId, params = {}) =>
  request(projectsPath(companyId, `/dashboard${buildQuery(params)}`));
export const getPortfolio = (companyId, params = {}) =>
  request(projectsPath(companyId, `/portfolio${buildQuery(params)}`));
export const getProject = (companyId, projectId) =>
  request(projectPath(companyId, projectId));
export const createProject = (companyId, payload) =>
  postJson(projectsPath(companyId), payload);
export const updateProject = (companyId, projectId, payload) =>
  patchJson(projectPath(companyId, projectId), payload);
export const transitionProject = (companyId, projectId, payload) =>
  postJson(projectPath(companyId, projectId, "/transition"), payload);
export const deleteProject = (companyId, projectId) =>
  del(projectPath(companyId, projectId));
export const getProjectProfitability = (companyId, projectId) =>
  request(projectPath(companyId, projectId, "/profitability"));
export const getMyAssignments = (companyId) =>
  request(projectsPath(companyId, "/my-assignments"));
// Purpose-limited picker (manage/finance/accounts/procurement
// manager roles); 403 for other roles -> manual-ID fallback in UI.
export const getProjectMemberPicker = (companyId, params = {}) =>
  request(projectsPath(companyId, `/member-picker${buildQuery(params)}`));
export const getEmployeeProjects = (companyId, membershipId) =>
  request(projectsPath(
    companyId, `/employees/${enc(membershipId)}/projects`));

// ---------------------------------------------------------- cost centers
export const listCostCenters = (companyId) =>
  request(projectsPath(companyId, "/cost-centers"));
export const createCostCenter = (companyId, payload) =>
  postJson(projectsPath(companyId, "/cost-centers"), payload);
export const updateCostCenter = (companyId, centerId, payload) =>
  patchJson(projectsPath(companyId, `/cost-centers/${enc(centerId)}`),
    payload);

// ---------------------------------------------------------- team / plan
export const listTeam = (companyId, projectId) =>
  request(projectPath(companyId, projectId, "/team"));
export const addTeamMember = (companyId, projectId, payload) =>
  postJson(projectPath(companyId, projectId, "/team"), payload);
export const updateTeamMember = (companyId, projectId, assignmentId, payload) =>
  patchJson(projectPath(companyId, projectId,
    `/team/${enc(assignmentId)}`), payload);
export const endTeamAssignment = (companyId, projectId, assignmentId) =>
  del(projectPath(companyId, projectId, `/team/${enc(assignmentId)}`));

export const listPhases = (companyId, projectId) =>
  request(projectPath(companyId, projectId, "/phases"));
export const createPhase = (companyId, projectId, payload) =>
  postJson(projectPath(companyId, projectId, "/phases"), payload);
export const updatePhase = (companyId, projectId, phaseId, payload) =>
  patchJson(projectPath(companyId, projectId,
    `/phases/${enc(phaseId)}`), payload);
export const deletePhase = (companyId, projectId, phaseId) =>
  del(projectPath(companyId, projectId, `/phases/${enc(phaseId)}`));

export const listMilestones = (companyId, projectId) =>
  request(projectPath(companyId, projectId, "/milestones"));
export const createMilestone = (companyId, projectId, payload) =>
  postJson(projectPath(companyId, projectId, "/milestones"), payload);
export const updateMilestone = (companyId, projectId, milestoneId, payload) =>
  patchJson(projectPath(companyId, projectId,
    `/milestones/${enc(milestoneId)}`), payload);
export const deleteMilestone = (companyId, projectId, milestoneId) =>
  del(projectPath(companyId, projectId,
    `/milestones/${enc(milestoneId)}`));
export const getProjectPlan = (companyId, projectId) =>
  request(projectPath(companyId, projectId, "/plan"));

// ------------------------------------------------- documents/notes/history
export const listDocuments = (companyId, projectId) =>
  request(projectPath(companyId, projectId, "/documents"));
export function uploadDocument(companyId, projectId, fields, file) {
  const body = new FormData();
  for (const [key, value] of Object.entries(fields || {})) {
    if (value !== null && value !== undefined && value !== "") {
      body.append(key, value);
    }
  }
  body.append("file", file);
  return request(projectPath(companyId, projectId, "/documents"), {
    method: "POST", body,
  });
}
export const downloadDocument = (companyId, projectId, documentId) =>
  request(projectPath(companyId, projectId,
    `/documents/${enc(documentId)}/download`), { blob: true });
export const deleteDocument = (companyId, projectId, documentId) =>
  del(projectPath(companyId, projectId, `/documents/${enc(documentId)}`));

export const listNotes = (companyId, projectId) =>
  request(projectPath(companyId, projectId, "/notes"));
export const createNote = (companyId, projectId, payload) =>
  postJson(projectPath(companyId, projectId, "/notes"), payload);
export const updateNote = (companyId, projectId, noteId, payload) =>
  patchJson(projectPath(companyId, projectId, `/notes/${enc(noteId)}`),
    payload);
export const deleteNote = (companyId, projectId, noteId) =>
  del(projectPath(companyId, projectId, `/notes/${enc(noteId)}`));
export const getProjectHistory = (companyId, projectId) =>
  request(projectPath(companyId, projectId, "/history"));
export const getProjectTimeline = (companyId, projectId) =>
  request(projectPath(companyId, projectId, "/timeline"));

// ------------------------------------------------- material requests
const materialPath = (companyId, projectId, suffix = "") =>
  projectPath(companyId, projectId, `/material-requests${suffix}`);
export const listMaterialRequests = (companyId, projectId, params = {}) =>
  request(materialPath(companyId, projectId, buildQuery(params)));
export const getMaterialRequest = (companyId, projectId, requestId) =>
  request(materialPath(companyId, projectId, `/${enc(requestId)}`));
export const createMaterialRequest = (companyId, projectId, payload) =>
  postJson(materialPath(companyId, projectId), payload);
export const updateMaterialRequest = (companyId, projectId, requestId, payload) =>
  patchJson(materialPath(companyId, projectId, `/${enc(requestId)}`), payload);
export const materialRequestAction = (
  companyId, projectId, requestId, action, payload = {}) =>
  postJson(materialPath(companyId, projectId,
    `/${enc(requestId)}/${action}`), payload);
export function uploadMaterialAttachment(
  companyId, projectId, requestId, title, file) {
  const body = new FormData();
  if (title) body.append("title", title);
  body.append("file", file);
  return request(materialPath(companyId, projectId,
    `/${enc(requestId)}/attachments`), { method: "POST", body });
}
export const downloadMaterialAttachment = (
  companyId, projectId, requestId, attachmentId) =>
  request(materialPath(companyId, projectId,
    `/${enc(requestId)}/attachments/${enc(attachmentId)}/download`),
  { blob: true });
export const deleteMaterialAttachment = (
  companyId, projectId, requestId, attachmentId) =>
  del(materialPath(companyId, projectId,
    `/${enc(requestId)}/attachments/${enc(attachmentId)}`));
export const getMaterialRequestHistory = (companyId, projectId, requestId) =>
  request(materialPath(companyId, projectId, `/${enc(requestId)}/history`));
export const getMaterialTraceability = (companyId, projectId, requestId) =>
  request(materialPath(companyId, projectId,
    `/${enc(requestId)}/traceability`));

// Approval inbox + policies (company-level)
export const getPendingApprovals = (companyId) =>
  request(`/procurement/companies/${enc(companyId)}`
    + "/project-material-approvals/pending");
const policyPath = (companyId, suffix = "") =>
  `/procurement/companies/${enc(companyId)}`
  + `/project-material-approval-policies${suffix}`;
export const listApprovalPolicies = (companyId) =>
  request(policyPath(companyId));
export const createApprovalPolicy = (companyId, payload) =>
  postJson(policyPath(companyId), payload);
export const updateApprovalPolicy = (companyId, policyId, payload) =>
  patchJson(policyPath(companyId, `/${enc(policyId)}`), payload);
export const deactivateApprovalPolicy = (companyId, policyId) =>
  del(policyPath(companyId, `/${enc(policyId)}`));

// ------------------------------------------------- budget / estimates
export const getEstimates = (companyId, projectId) =>
  request(projectPath(companyId, projectId, "/estimates"));
export const putEstimates = (companyId, projectId, lines) =>
  putJson(projectPath(companyId, projectId, "/estimates"), { lines });
export const getBudget = (companyId, projectId) =>
  request(projectPath(companyId, projectId, "/budget"));
export const createBudgetRevision = (companyId, projectId, payload) =>
  postJson(projectPath(companyId, projectId, "/budget-revisions"), payload);
export const budgetRevisionAction = (
  companyId, projectId, revisionId, action, payload = {}) =>
  postJson(projectPath(companyId, projectId,
    `/budget-revisions/${enc(revisionId)}/${action}`), payload);

// ------------------------------------------------- expenses / labour
export const listExpenses = (companyId, projectId, params = {}) =>
  request(projectPath(companyId, projectId,
    `/expenses${buildQuery(params)}`));
export const createExpense = (companyId, projectId, payload) =>
  postJson(projectPath(companyId, projectId, "/expenses"), payload);
export const expenseAction = (
  companyId, projectId, expenseId, action, payload = {}) =>
  postJson(projectPath(companyId, projectId,
    `/expenses/${enc(expenseId)}/${action}`), payload);

export const listLaborEntries = (companyId, projectId, params = {}) =>
  request(projectPath(companyId, projectId,
    `/labor-entries${buildQuery(params)}`));
export const createLaborEntry = (companyId, projectId, payload) =>
  postJson(projectPath(companyId, projectId, "/labor-entries"), payload);
export const laborAction = (
  companyId, projectId, entryId, action, payload = {}) =>
  postJson(projectPath(companyId, projectId,
    `/labor-entries/${enc(entryId)}/${action}`), payload);

// ------------------------------------------------- materials / inventory
export const getProjectMaterials = (companyId, projectId, params = {}) =>
  request(projectPath(companyId, projectId,
    `/materials${buildQuery(params)}`));
export const reserveMaterial = (companyId, projectId, payload) =>
  postJson(projectPath(companyId, projectId, "/materials/reserve"), payload);
export const releaseReservation = (companyId, projectId, movementId) =>
  postJson(projectPath(companyId, projectId,
    `/materials/reservations/${enc(movementId)}/release`), {});
export const issueMaterial = (companyId, projectId, payload) =>
  postJson(projectPath(companyId, projectId, "/materials/issue"), payload);
export const returnMaterial = (companyId, projectId, payload) =>
  postJson(projectPath(companyId, projectId, "/materials/return"), payload);
export const transferMaterial = (companyId, projectId, payload) =>
  postJson(projectPath(companyId, projectId, "/materials/transfer"), payload);

// ------------------------------------------------- financials / reports
export const getProjectFinancials = (companyId, projectId) =>
  request(projectPath(companyId, projectId, "/financials"));
export const listProjectReports = (companyId) =>
  request(projectsPath(companyId, "/reports"));
export const getProjectReport = (companyId, reportName, params = {}) =>
  request(projectsPath(companyId,
    `/reports/${enc(reportName)}${buildQuery(params)}`));
export const downloadProjectReportCsv = (companyId, reportName, params = {}) =>
  request(projectsPath(companyId,
    `/reports/${enc(reportName)}${buildQuery({ ...params, format: "csv" })}`),
  { blob: true });
