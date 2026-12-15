import { API_BASE_URL, getToken } from "./api";

async function inventoryRequest(path, options = {}) {
  const headers = {
    Accept: "application/json",
    ...(options.headers || {}),
  };

  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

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

const base = (companyId) =>
  `/procurement/companies/${encodeURIComponent(companyId)}/inventory`;

function post(path, payload) {
  return inventoryRequest(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function getWarehouses(companyId) {
  return inventoryRequest(`${base(companyId)}/warehouses`);
}

export function createWarehouse(companyId, payload) {
  return post(`${base(companyId)}/warehouses`, payload);
}

export function getInventoryItems(companyId) {
  return inventoryRequest(`${base(companyId)}/items`);
}

export function createInventoryItem(companyId, payload) {
  return post(`${base(companyId)}/items`, payload);
}

export function updateInventoryItem(companyId, itemId, payload) {
  return inventoryRequest(
    `${base(companyId)}/items/${encodeURIComponent(itemId)}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
}

export function getInventoryBalances(companyId, warehouseId = "") {
  const query = warehouseId
    ? `?warehouse_id=${encodeURIComponent(warehouseId)}`
    : "";

  return inventoryRequest(`${base(companyId)}/balances${query}`);
}

export function getInventoryMovements(
  companyId,
  warehouseId = "",
  itemId = ""
) {
  const params = new URLSearchParams();

  if (warehouseId) params.set("warehouse_id", warehouseId);
  if (itemId) params.set("item_id", itemId);

  params.set("limit", "200");

  return inventoryRequest(
    `${base(companyId)}/movements?${params.toString()}`
  );
}

export function receivePurchaseOrder(companyId, payload) {
  return post(`${base(companyId)}/receipts`, payload);
}

export function createInventoryOpeningBalance(companyId, payload) {
  return post(`${base(companyId)}/opening-balances`, payload);
}

export function issueInventoryStock(companyId, payload) {
  return post(`${base(companyId)}/issues`, payload);
}

export function getInventoryReservations(companyId) {
  return inventoryRequest(`${base(companyId)}/reservations`);
}

export function createInventoryReservation(companyId, payload) {
  return post(`${base(companyId)}/reservations`, payload);
}

export function releaseInventoryReservation(companyId, reservationId, payload = {}) {
  return post(`${base(companyId)}/reservations/${encodeURIComponent(reservationId)}/release`, payload);
}

export function fulfillInventoryReservation(companyId, reservationId, payload) {
  return post(`${base(companyId)}/reservations/${encodeURIComponent(reservationId)}/fulfill`, payload);
}

export function getReturnableInventoryIssues(companyId) {
  return inventoryRequest(`${base(companyId)}/returnable-issues`);
}

export function returnInventoryStock(companyId, payload) {
  return post(`${base(companyId)}/returns`, payload);
}

export function transferInventoryStock(companyId, payload) {
  return post(`${base(companyId)}/transfers`, payload);
}

export function createInventoryAdjustment(companyId, payload) {
  return post(`${base(companyId)}/adjustments`, payload);
}

export function getPurchaseOrderReceivedQuantities(
  companyId,
  purchaseOrderId,
  purchaseOrderType = "rfq"
) {
  return inventoryRequest(
    `${base(companyId)}/purchase-orders/${encodeURIComponent(
      purchaseOrderId
    )}/received-quantities?purchase_order_type=${encodeURIComponent(purchaseOrderType)}`
  );
}

export function getInventoryReceipts(companyId) {
  return inventoryRequest(`${base(companyId)}/receipts`);
}

export function getSupplierReturns(companyId) {
  return inventoryRequest(`${base(companyId)}/supplier-returns`);
}

export function updateSupplierReturnStatus(companyId, inspectionId, payload) {
  return post(`${base(companyId)}/supplier-returns/${encodeURIComponent(inspectionId)}/status`, payload);
}

export function getInventoryBins(companyId, warehouseId = "") {
  const query = warehouseId ? `?warehouse_id=${encodeURIComponent(warehouseId)}` : "";
  return inventoryRequest(`${base(companyId)}/bins${query}`);
}
export function createInventoryBin(companyId, payload) {
  return post(`${base(companyId)}/bins`, payload);
}
export function updateInventoryBin(companyId, binId, payload) {
  return inventoryRequest(`${base(companyId)}/bins/${encodeURIComponent(binId)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function getInventoryLots(companyId, itemId = "") {
  const query = itemId ? `?item_id=${encodeURIComponent(itemId)}` : "";
  return inventoryRequest(`${base(companyId)}/lots${query}`);
}

export function getInventoryLotBalances(companyId, filters = {}, itemId = "", includeExpired = true) {
  const normalized = typeof filters === "string"
    ? { warehouse_id: filters, item_id: itemId, include_expired: String(includeExpired) }
    : filters || {};
  const params = new URLSearchParams();
  Object.entries(normalized).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  });
  const query = params.toString();
  return inventoryRequest(`${base(companyId)}/lot-balances${query ? `?${query}` : ""}`);
}

export function getInventorySerials(companyId, filters = {}, warehouseId = "", status = "") {
  const normalized = typeof filters === "string"
    ? { item_id: filters, warehouse_id: warehouseId, status }
    : filters || {};
  const params = new URLSearchParams();
  Object.entries(normalized).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  });
  const query = params.toString();
  return inventoryRequest(`${base(companyId)}/serials${query ? `?${query}` : ""}`);
}

export function getInventoryTrackingHistory(companyId, filters = {}) {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  const query = params.toString();
  return inventoryRequest(`${base(companyId)}/tracking-history${query ? `?${query}` : ""}`);
}


export function getInventoryValuation(companyId) {
  return inventoryRequest(`${base(companyId)}/valuation`);
}

export function seedInventoryValuation(companyId, payload) {
  return post(`${base(companyId)}/valuation/seed`, payload);
}

export function getInventoryCostTransactions(companyId, itemId, warehouseId = "", pagination = {}) {
  const params = new URLSearchParams();
  if (warehouseId) params.set("warehouse_id", warehouseId);
  if (pagination.limit != null) params.set("limit", String(pagination.limit));
  if (pagination.offset != null) params.set("offset", String(pagination.offset));
  const query = params.toString();
  return inventoryRequest(`${base(companyId)}/valuation/${encodeURIComponent(itemId)}/transactions${query ? `?${query}` : ""}`);
}


export function getInventoryReconciliation(companyId) {
  return inventoryRequest(`${base(companyId)}/reconciliation`);
}
