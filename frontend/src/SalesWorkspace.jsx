import React, { useCallback, useEffect, useState } from "react";
import {
  getSalesCustomers, getSalesItems, getSalesWarehouses,
  getSalesQuotations, createSalesQuotation, salesQuotationAction,
  getSalesOrders, createSalesOrder, salesOrderAction, getSalesReport,
  getSalesOrderFulfillment,
} from "./services/api";
import { stripCostFields, humanize } from "./services/operationsPaths";

// Enterprise batch 3 (minimal): list quotations/orders, create either,
// and drive the status actions the API enforces (send/accept/convert,
// submit/approve/confirm). Delivery, invoicing, payments and returns
// are API-complete; their screens are deferred.
const labels = {
  ar: {
    title: "المبيعات", subtitle: "عروض أسعار العملاء وأوامر البيع والتسليم",
    quotations: "عروض الأسعار", orders: "أوامر البيع", create: "إنشاء",
    quotation: "عرض سعر", order: "أمر بيع", customer: "العميل",
    item: "الصنف", warehouse: "المستودع", number: "الرقم", qty: "الكمية",
    price: "سعر الوحدة", discount: "الخصم", tax: "الضريبة %",
    status: "الحالة", total: "الإجمالي", refresh: "تحديث",
    send: "إرسال", accept: "قبول", convert: "تحويل إلى أمر",
    submit: "تقديم للاعتماد", approve: "اعتماد", confirm: "تأكيد وحجز مخزون",
    empty: "لا توجد سجلات بعد", error: "تعذر تنفيذ العملية",
    choose: "اختر", saved: "تم الحفظ",
    manufacturing: "تقدم التصنيع", fulfillment: "حالة التنفيذ",
    ordered: "المطلوب", delivered: "المسلّم", reserved: "المحجوز",
    produced: "المنتج", toProduce: "للإنتاج",
    expectedDelivery: "التسليم المتوقع", requiredDate: "تاريخ الاحتياج",
    delayed: "متأخر", blocked: "محظور", surplusReview: "مراجعة فائض",
    changeApproval: "اعتماد تغيير مطلوب", productionOrder: "أمر إنتاج",
    allocated: "المخصص", loading: "جارٍ التحميل...",
  },
  en: {
    title: "Sales", subtitle: "Customer quotations, sales orders and delivery",
    quotations: "Quotations", orders: "Sales orders", create: "Create",
    quotation: "Quotation", order: "Sales order", customer: "Customer",
    item: "Item", warehouse: "Warehouse", number: "Number", qty: "Quantity",
    price: "Unit price", discount: "Discount", tax: "Tax %",
    status: "Status", total: "Total", refresh: "Refresh",
    send: "Send", accept: "Accept", convert: "Convert to order",
    submit: "Submit for approval", approve: "Approve",
    confirm: "Confirm & reserve stock",
    empty: "No records yet", error: "Could not complete the operation",
    choose: "Select", saved: "Saved",
    manufacturing: "Manufacturing progress", fulfillment: "Fulfillment",
    ordered: "Ordered", delivered: "Delivered", reserved: "Reserved",
    produced: "Produced", toProduce: "To produce",
    expectedDelivery: "Expected delivery", requiredDate: "Required date",
    delayed: "Delayed", blocked: "Blocked", surplusReview: "Surplus review",
    changeApproval: "Change approval required",
    productionOrder: "Production order", allocated: "Allocated",
    loading: "Loading...",
  },
  fr: {
    title: "Ventes", subtitle: "Devis clients, commandes et livraisons",
    quotations: "Devis", orders: "Commandes de vente", create: "Créer",
    quotation: "Devis", order: "Commande", customer: "Client",
    item: "Article", warehouse: "Entrepôt", number: "Numéro", qty: "Quantité",
    price: "Prix unitaire", discount: "Remise", tax: "Taxe %",
    status: "Statut", total: "Total", refresh: "Actualiser",
    send: "Envoyer", accept: "Accepter", convert: "Convertir en commande",
    submit: "Soumettre", approve: "Approuver",
    confirm: "Confirmer et réserver",
    empty: "Aucun enregistrement", error: "Opération impossible",
    choose: "Choisir", saved: "Enregistré",
    manufacturing: "Avancement fabrication", fulfillment: "Exécution",
    ordered: "Commandé", delivered: "Livré", reserved: "Réservé",
    produced: "Produit", toProduce: "À produire",
    expectedDelivery: "Livraison prévue", requiredDate: "Date requise",
    delayed: "En retard", blocked: "Bloqué",
    surplusReview: "Revue du surplus",
    changeApproval: "Approbation de changement requise",
    productionOrder: "Ordre de production", allocated: "Alloué",
    loading: "Chargement...",
  },
};

const stamp = () => new Date().toISOString().replace(/[-:T.Z]/g, "").slice(0, 14);

export default function SalesWorkspace({ company, language = "en" }) {
  const t = labels[language] || labels.en;
  const [customers, setCustomers] = useState([]);
  const [items, setItems] = useState([]);
  const [warehouses, setWarehouses] = useState([]);
  const [quotations, setQuotations] = useState([]);
  const [orders, setOrders] = useState([]);
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [fulfillment, setFulfillment] = useState({});
  const [fulfillmentBusy, setFulfillmentBusy] = useState("");
  const [form, setForm] = useState({
    kind: "quotation", customer_id: "", item_id: "", warehouse_id: "",
    quantity: "1", unit_price: "0", discount_amount: "0",
    tax_rate_percent: "0",
  });

  const refresh = useCallback(async () => {
    if (!company?.id) { setLoading(false); return; }
    setBusy(true); setLoading(true); setError("");
    try {
      const [c, i, w, q, o, r] = await Promise.all([
        getSalesCustomers(company.id), getSalesItems(company.id),
        getSalesWarehouses(company.id), getSalesQuotations(company.id),
        getSalesOrders(company.id), getSalesReport(company.id),
      ]);
      setCustomers(c || []); setItems(i || []); setWarehouses(w || []);
      setQuotations(q || []); setOrders(o || []); setReport(r || null);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false); setLoading(false);
    }
  }, [company?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { refresh(); }, [refresh]);

  async function run(action) {
    setBusy(true); setError(""); setNotice("");
    try {
      await action();
      setNotice(t.saved);
      await refresh();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }

  // Manufacturing progress per sales order: quantities/dates only.
  // The fulfillment API returns no costs; stripCostFields is a
  // defense-in-depth guard before rendering.
  async function toggleFulfillment(order) {
    if (fulfillment[order.id]) {
      setFulfillment({ ...fulfillment, [order.id]: null });
      return;
    }
    setFulfillmentBusy(order.id); setError("");
    try {
      const data = await getSalesOrderFulfillment(company.id, order.id);
      setFulfillment({ ...fulfillment, [order.id]: stripCostFields(data) });
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setFulfillmentBusy("");
    }
  }

  function fulfillmentPanel(order) {
    const data = fulfillment[order.id];
    if (!data) return null;
    const warnings = (line) => [
      line.is_delayed ? t.delayed : null,
      line.blocked_reason ? `${t.blocked}: ${line.blocked_reason}` : null,
      line.surplus_review_required ? t.surplusReview : null,
      line.change_approval_required ? t.changeApproval : null,
    ].filter(Boolean);
    return (
      <div style={{
        border: "1px solid rgba(127,127,127,.25)", borderRadius: 10,
        padding: 12, margin: "8px 0", display: "grid", gap: 8,
      }}>
        <strong>
          {t.manufacturing} · {t.fulfillment}:{" "}
          {humanize(data.fulfillment_status)}
          {data.is_delayed ? ` · ${t.delayed}` : ""}
          {data.expected_delivery_date
            ? ` · ${t.expectedDelivery}: ${data.expected_delivery_date}` : ""}
        </strong>
        {(data.lines || []).map((line) => (
          <div key={line.order_line_id} style={{ display: "grid", gap: 4 }}>
            <span>
              {items.find((i) => i.id === line.item_id)?.name
                || String(line.item_id).slice(0, 8)}
              {" · "}{humanize(line.fulfillment_status)}
              {" · "}{t.ordered}: {line.ordered_quantity}
              {" · "}{t.reserved}: {line.reserved_quantity}
              {" · "}{t.produced}: {line.produced_quantity}
              {" · "}{t.toProduce}: {line.quantity_to_produce}
              {" · "}{t.delivered}: {line.delivered_quantity}
              {line.required_date
                ? ` · ${t.requiredDate}: ${line.required_date}` : ""}
              {line.expected_completion_date
                ? ` · ${t.expectedDelivery}: ${line.expected_delivery_date || line.expected_completion_date}` : ""}
            </span>
            {warnings(line).map((warning) => (
              <span key={warning} role="alert">⚠ {warning}</span>))}
            {(line.production_orders || []).map((production) => (
              <span key={production.production_order_id}>
                {t.productionOrder} {production.order_number}
                {" · "}{humanize(production.status)}
                {" · "}{t.allocated}: {production.allocated_quantity}
                {" · "}{t.produced}: {production.accepted_quantity}
                {production.due_date ? ` · ${production.due_date}` : ""}
              </span>))}
          </div>
        ))}
      </div>
    );
  }

  function create(event) {
    event.preventDefault();
    const line = {
      item_id: form.item_id, quantity: form.quantity,
      unit_price: form.unit_price, discount_amount: form.discount_amount,
      tax_rate_percent: form.tax_rate_percent,
    };
    if (form.kind === "quotation") {
      run(() => createSalesQuotation(company.id, {
        customer_id: form.customer_id,
        quotation_number: `Q-${stamp()}`,
        lines: [line],
      }));
    } else {
      run(() => createSalesOrder(company.id, {
        customer_id: form.customer_id,
        order_number: `SO-${stamp()}`,
        warehouse_id: form.warehouse_id || null,
        lines: [line],
      }));
    }
  }

  const field = (label, control) => (
    <label style={{ display: "grid", gap: 4, fontSize: 13 }}>
      <span>{label}</span>{control}
    </label>
  );
  const input = (key, type = "text") => (
    <input type={type} value={form[key]} required
      onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
  );
  const select = (key, options, render) => (
    <select value={form[key]} required
      onChange={(e) => setForm({ ...form, [key]: e.target.value })}>
      <option value="">{t.choose}</option>
      {options.map((option) => (
        <option key={option.id} value={option.id}>{render(option)}</option>
      ))}
    </select>
  );

  const table = (rows, numberKey, actions) => (
    rows.length === 0 ? (loading ? <p role="status">{t.loading}</p> : <p>{t.empty}</p>) : (
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead><tr>
          <th align="start">{t.number}</th><th align="start">{t.status}</th>
          <th align="end">{t.total}</th><th />
        </tr></thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td>{row[numberKey]}</td>
              <td>{row.status}{row.invoice_status ? ` · ${row.invoice_status}` : ""}</td>
              <td align="end">{row.total_amount} {row.currency}</td>
              <td align="end">{actions(row)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    )
  );

  return (
    <section style={{ display: "grid", gap: 16, padding: 16 }}>
      <header>
        <h2 style={{ margin: 0 }}>{t.title}</h2>
        <p style={{ margin: "4px 0 0" }}>{t.subtitle}</p>
        {report && (
          <p style={{ margin: "4px 0 0" }}>
            {t.orders}: {report.orders} · {t.total}: {report.total_amount}
          </p>
        )}
      </header>
      {loading && <div role="status" aria-live="polite">{t.loading}</div>}
      {error && <div role="alert">{error}</div>}
      {notice && <div>{notice}</div>}
      <form onSubmit={create}
        style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "end" }}>
        {field(t.create, (
          <select value={form.kind}
            onChange={(e) => setForm({ ...form, kind: e.target.value })}>
            <option value="quotation">{t.quotation}</option>
            <option value="order">{t.order}</option>
          </select>
        ))}
        {field(t.customer, select("customer_id", customers,
          (c) => `${c.customer_code} — ${c.name}`))}
        {field(t.item, select("item_id", items,
          (i) => `${i.sku} — ${i.name}`))}
        {form.kind === "order" && field(t.warehouse, (
          <select value={form.warehouse_id}
            onChange={(e) => setForm({ ...form, warehouse_id: e.target.value })}>
            <option value="">{t.choose}</option>
            {warehouses.map((w) => (
              <option key={w.id} value={w.id}>
                {w.warehouse_code} — {w.name}
              </option>
            ))}
          </select>
        ))}
        {field(t.qty, input("quantity", "number"))}
        {field(t.price, input("unit_price", "number"))}
        {field(t.discount, input("discount_amount", "number"))}
        {field(t.tax, input("tax_rate_percent", "number"))}
        <button type="submit" disabled={busy}>{t.create}</button>
        <button type="button" disabled={busy} onClick={refresh}>{t.refresh}</button>
      </form>
      <div>
        <h3>{t.quotations}</h3>
        {table(quotations, "quotation_number", (row) => (
          <>
            {row.status === "draft" && (
              <button disabled={busy} onClick={() => run(() =>
                salesQuotationAction(company.id, row.id, "send"))}>{t.send}</button>
            )}
            {row.status === "sent" && (
              <button disabled={busy} onClick={() => run(() =>
                salesQuotationAction(company.id, row.id, "accept"))}>{t.accept}</button>
            )}
            {row.status === "accepted" && (
              <button disabled={busy} onClick={() => run(() =>
                salesQuotationAction(company.id, row.id, "convert-to-order", {
                  order_number: `SO-${stamp()}`,
                  warehouse_id: warehouses[0]?.id || null,
                }))}>{t.convert}</button>
            )}
          </>
        ))}
      </div>
      <div>
        <h3>{t.orders}</h3>
        {table(orders, "order_number", (row) => (
          <>
            {row.status === "draft" && (
              <button disabled={busy} onClick={() => run(() =>
                salesOrderAction(company.id, row.id, "submit"))}>{t.submit}</button>
            )}
            {row.status === "pending_approval" && (
              <button disabled={busy} onClick={() => run(() =>
                salesOrderAction(company.id, row.id, "approve"))}>{t.approve}</button>
            )}
            {row.status === "approved" && (
              <button disabled={busy} onClick={() => run(() =>
                salesOrderAction(company.id, row.id, "confirm", {
                  warehouse_id: row.warehouse_id || warehouses[0]?.id || null,
                }))}>{t.confirm}</button>
            )}
            <button disabled={fulfillmentBusy === row.id}
              onClick={() => toggleFulfillment(row)}>
              {fulfillmentBusy === row.id ? t.loading : t.manufacturing}
            </button>
          </>
        ))}
        {orders.map((row) => (
          <React.Fragment key={`fulfillment-${row.id}`}>
            {fulfillmentPanel(row)}
          </React.Fragment>
        ))}
      </div>
    </section>
  );
}
