
import { API_BASE_URL, getToken } from "./api";

async function employeeRequest(path, options = {}) {
  const headers = {
    Accept: "application/json",
    ...(options.headers || {}),
  };

  const token = getToken();

  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  let response;

  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
    });
  } catch {
    throw new Error("تعذر الاتصال بخادم NOVA.");
  }

  const contentType = response.headers.get("content-type") || "";
  let data = null;

  try {
    data = contentType.includes("application/json")
      ? await response.json()
      : await response.text();
  } catch {
    data = null;
  }

  if (!response.ok) {
    const detail =
      data && typeof data === "object"
        ? data.detail || data.message
        : data;

    const message = Array.isArray(detail)
      ? detail.map((item) => item.msg || String(item)).join(" | ")
      : typeof detail === "string"
        ? detail
        : "تعذر تنفيذ العملية.";

    throw new Error(`${message} (HTTP ${response.status})`);
  }

  return data;
}

const membersBase = (companyId) =>
  `/procurement/companies/${encodeURIComponent(companyId)}/members`;

function jsonRequest(method, body) {
  return {
    method,
    headers: {
      "Content-Type": "application/json",
    },
    ...(body === undefined
      ? {}
      : { body: JSON.stringify(body) }),
  };
}

export function getEmployees(companyId) {
  return employeeRequest(membersBase(companyId));
}

export function addEmployee(companyId, payload) {
  return employeeRequest(
    `${membersBase(companyId)}/invite`,
    jsonRequest("POST", payload)
  );
}

export function changeEmployeeRole(
  companyId,
  membershipId,
  role
) {
  return employeeRequest(
    `${membersBase(companyId)}/${encodeURIComponent(membershipId)}/role`,
    jsonRequest("PATCH", { role })
  );
}

export function setEmployeeAwardPermission(
  companyId,
  membershipId,
  can_approve_awards
) {
  return employeeRequest(
    `${membersBase(companyId)}/${encodeURIComponent(membershipId)}/award-permission`,
    jsonRequest("PATCH", { can_approve_awards })
  );
}

export function deactivateEmployee(companyId, membershipId) {
  return employeeRequest(
    `${membersBase(companyId)}/${encodeURIComponent(membershipId)}/deactivate`,
    jsonRequest("PATCH")
  );
}

export function getEmployeePermissionAudit(companyId) {
  return employeeRequest(
    `${membersBase(companyId)}/permission-audit`
  );
}

export function setEmployeeModuleAccess(companyId, membershipId, visible_modules, editable_modules) {
  return employeeRequest(
    membersBase(companyId) + "/" + encodeURIComponent(membershipId) + "/module-access",
    jsonRequest("PATCH", { visible_modules, editable_modules })
  );
}

export function setEmployeeModuleAdminDelegation(companyId, membershipId, can_manage_member_modules) {
  return employeeRequest(
    membersBase(companyId) + "/" + encodeURIComponent(membershipId) + "/module-admin-delegation",
    jsonRequest("PATCH", { can_manage_member_modules })
  );
}
