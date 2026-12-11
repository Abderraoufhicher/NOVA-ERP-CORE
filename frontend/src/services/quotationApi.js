
const isCloudflarePages =
  typeof window !== "undefined" &&
  window.location.hostname.endsWith(".pages.dev");

const API_BASE_URL = (
  isCloudflarePages
    ? "/api"
    : (import.meta.env.VITE_API_BASE_URL || "https://nova-api-xpv0.onrender.com")
).replace(/\/+$/, "");

const TOKEN_KEY = "nova_access_token";

async function quotationRequest(path, body) {
  const token = sessionStorage.getItem(TOKEN_KEY);

  let response;

  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("تعذر الاتصال بخادم NOVA. تحقق من اتصال الإنترنت.");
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

async function quotationGet(path) {
  const token = sessionStorage.getItem(TOKEN_KEY);

  let response;

  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: "GET",
      headers: {
        Accept: "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
    });
  } catch {
    throw new Error("تعذر الاتصال بخادم NOVA.");
  }

  const data = await response.json().catch(() => null);

  if (!response.ok) {
    const detail = data?.detail || data?.message || "تعذر تحميل البيانات.";
    throw new Error(
      `${typeof detail === "string" ? detail : JSON.stringify(detail)} (HTTP ${response.status})`
    );
  }

  return data;
}

export async function getRFQQuotations(companyId, rfqId) {
  return quotationGet(
    `/procurement/companies/${encodeURIComponent(companyId)}/rfqs/${encodeURIComponent(rfqId)}/quotations`
  );
}

export async function createRFQQuotation(
  companyId,
  rfqId,
  rfqSupplierId,
  payload
) {
  return quotationRequest(
    `/procurement/companies/${encodeURIComponent(companyId)}/rfqs/${encodeURIComponent(rfqId)}/suppliers/${encodeURIComponent(rfqSupplierId)}/quotation`,
    payload
  );
}

export async function compareRFQQuotations(companyId, rfqId) {
  return quotationRequest(
    `/procurement/companies/${encodeURIComponent(companyId)}/rfqs/${encodeURIComponent(rfqId)}/quotations/compare`,
    {
      weights: {
        price: 50,
        delivery: 25,
        payment_terms: 0,
        delivery_terms: 0,
        validity: 15,
        completeness: 10,
      },
      assessments: [],
    }
  );
}
