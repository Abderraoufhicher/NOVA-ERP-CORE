
import { getToken, clearToken } from "./api";

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ||
  "https://nova-api-xpv0.onrender.com"
).replace(/\/+$/, "");

function companyPath(companyId) {
  return (
    `/procurement/companies/${encodeURIComponent(companyId)}` +
    `/manual-purchase-orders`
  );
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
    if (contentType.includes("application/json")) {
      data = await response.json();
    } else {
      data = await response.text();
    }
  } catch {
    data = null;
  }

  if (!response.ok) {
    if (response.status === 401) {
      clearToken();
      if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("nova:session-expired"));
      throw new Error("انتهت جلسة NOVA أو لم تعد صالحة. يرجى تسجيل الدخول مجدداً (HTTP 401)");
    }

    if (response.status === 503) {
      throw new Error("الخدمة تستيقظ، حاول بعد دقيقة (HTTP 503)");
    }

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

function jsonRequest(method, path, payload = {}) {
  return request(path, {
    method,
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

function normalizePayload(payload) {
  return {
    supplier_id: payload.supplier_id,
    currency: (payload.currency || "AED").toUpperCase(),

    project_name: payload.project_name?.trim() || null,
    cost_center: payload.cost_center?.trim() || null,

    tax_amount: Number(payload.tax_amount || 0),
    discount_amount: Number(payload.discount_amount || 0),

    payment_terms: payload.payment_terms?.trim() || null,
    delivery_terms: payload.delivery_terms?.trim() || null,

    delivery_days:
      payload.delivery_days === "" ||
      payload.delivery_days == null
        ? null
        : Number(payload.delivery_days),

    delivery_location:
      payload.delivery_location?.trim() || null,

    items: (payload.items || []).map((item) => ({
      catalog_item_id: item.catalog_item_id || item.item_id || null,
      item_no: item.item_no?.trim() || null,
      item_description: item.item_description.trim(),
      specification: item.specification?.trim() || null,
      category: item.category?.trim() || null,
      quantity: Number(item.quantity),
      unit: item.unit.trim(),
      unit_price: Number(item.unit_price),
      notes: item.notes?.trim() || null,
    })),
  };
}

export function getManualPurchaseOrders(companyId, limit = 50, offset = 0) {
  const pageSize = Math.max(1, Math.min(200, Number(limit) || 50));
  const pageOffset = Math.max(0, Number(offset) || 0);
  return request(`${companyPath(companyId)}?limit=${pageSize}&offset=${pageOffset}`);
}

export function createManualPurchaseOrder(companyId, payload) {
  return jsonRequest(
    "POST",
    companyPath(companyId),
    normalizePayload(payload)
  );
}

export function updateManualPurchaseOrder(
  companyId,
  orderId,
  payload,
  reason
) {
  return jsonRequest(
    "PUT",
    `${companyPath(companyId)}/${encodeURIComponent(orderId)}`,
    {
      ...normalizePayload(payload),
      reason: reason.trim(),
    }
  );
}

export function issueManualPurchaseOrder(
  companyId,
  orderId,
  comment
) {
  return jsonRequest(
    "POST",
    `${companyPath(companyId)}/${encodeURIComponent(orderId)}/issue`,
    { comment: comment.trim() }
  );
}

export function cancelManualPurchaseOrder(
  companyId,
  orderId,
  reason
) {
  return jsonRequest(
    "POST",
    `${companyPath(companyId)}/${encodeURIComponent(orderId)}/cancel`,
    { reason: reason.trim() }
  );
}
