
import { getToken, clearToken } from "./api";

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ||
  "https://nova-api-xpv0.onrender.com"
).replace(/\/+$/, "");

function getHeaders(json = false) {
  const headers = { Accept: "application/json" };
  if (json) headers["Content-Type"] = "application/json";

  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  return headers;
}

async function request(path, options = {}) {
  let response;

  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers: {
        ...getHeaders(Boolean(options.body)),
        ...(options.headers || {}),
      },
    });
  } catch {
    throw new Error(
      "Unable to connect to NOVA server. Check your internet connection."
    );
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
    let detail = data;

    if (data && typeof data === "object") {
      detail = data.detail || data.message;
    }

    if (response.status === 401) {
      clearToken();
      if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("nova:session-expired"));
      throw new Error("انتهت جلسة NOVA أو لم تعد صالحة. يرجى تسجيل الدخول مجدداً (HTTP 401)");
    }

    if (response.status === 503) {
      throw new Error("الخدمة تستيقظ، حاول بعد دقيقة (HTTP 503)");
    }

    if (Array.isArray(detail)) {
      detail = detail
        .map((item) => item.msg || String(item))
        .join(" | ");
    }

    throw new Error(
      `${detail || "The server could not complete your request."} (HTTP ${response.status})`
    );
  }

  return data;
}

function postJson(path, payload = {}) {
  return request(path, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

function rfqPath(companyId, rfqId) {
  return (
    `/procurement/companies/${encodeURIComponent(companyId)}` +
    `/rfqs/${encodeURIComponent(rfqId)}`
  );
}

function companyPath(companyId) {
  return `/procurement/companies/${encodeURIComponent(companyId)}`;
}

// Quotations

export async function getAwardQuotations(companyId, rfqId) {
  return request(`${rfqPath(companyId, rfqId)}/quotations`);
}

// Award decisions

export async function getAwardDecisions(companyId, rfqId) {
  return request(`${rfqPath(companyId, rfqId)}/award-decisions`);
}

export async function createAwardDecision(companyId, rfqId, payload) {
  return postJson(`${rfqPath(companyId, rfqId)}/award-decisions`, {
    quotation_id: payload.quotation_id,
    selection_reason: payload.selection_reason,
    decision_notes: payload.decision_notes || null,
    comparison_snapshot: payload.comparison_snapshot || null,
  });
}

export async function resubmitAwardDecision(
  companyId,
  rfqId,
  decisionId,
  payload
) {
  return postJson(
    `${rfqPath(companyId, rfqId)}/award-decisions/${encodeURIComponent(decisionId)}/resubmit`,
    {
      quotation_id: payload.quotation_id,
      selection_reason: payload.selection_reason,
      decision_notes: payload.decision_notes || null,
      comparison_snapshot: payload.comparison_snapshot || null,
    }
  );
}

export async function approveAwardDecision(
  companyId,
  rfqId,
  decisionId,
  comment
) {
  return postJson(
    `${rfqPath(companyId, rfqId)}/award-decisions/${encodeURIComponent(decisionId)}/approve`,
    { comment }
  );
}

export async function rejectAwardDecision(
  companyId,
  rfqId,
  decisionId,
  comment
) {
  return postJson(
    `${rfqPath(companyId, rfqId)}/award-decisions/${encodeURIComponent(decisionId)}/reject`,
    { comment }
  );
}

export async function getAwardAudit(companyId, rfqId, decisionId) {
  return request(
    `${rfqPath(companyId, rfqId)}/award-decisions/${encodeURIComponent(decisionId)}/audit`
  );
}

// Purchase orders

export async function getPurchaseOrders(companyId, limit = 50, offset = 0) {
  return request(`${companyPath(companyId)}/purchase-orders?limit=${Math.max(1, Math.min(200, Number(limit) || 50))}&offset=${Math.max(0, Number(offset) || 0)}`);
}

export async function getPurchaseOrder(companyId, orderId) {
  return request(
    `${companyPath(companyId)}/purchase-orders/${encodeURIComponent(orderId)}`
  );
}

export async function createPurchaseOrder(companyId, rfqId, decisionId) {
  return postJson(
    `${rfqPath(companyId, rfqId)}/awards/${encodeURIComponent(decisionId)}/purchase-order`,
    {}
  );
}

export async function issuePurchaseOrder(companyId, orderId, comment) {
  return postJson(
    `${companyPath(companyId)}/purchase-orders/${encodeURIComponent(orderId)}/issue`,
    { comment }
  );
}

export async function cancelPurchaseOrder(companyId, orderId, reason) {
  return postJson(
    `${companyPath(companyId)}/purchase-orders/${encodeURIComponent(orderId)}/cancel`,
    { reason: reason.trim() }
  );
}
