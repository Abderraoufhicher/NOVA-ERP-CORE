import React, { useCallback, useEffect, useState } from "react";
import {
  getSalesCustomers, getSalesItems, getSalesWarehouses,
  getSalesQuotations, createSalesQuotation, salesQuotationAction,
  getSalesOrders, createSalesOrder, salesOrderAction, getSalesReport,
} from "./services/api";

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
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [form, setForm] = useState({
    kind: "quotation", customer_id: "", item_id: "", warehouse_id: "",
    quantity: "1", unit_price: "0", discount_amount: "0",
    tax_rate_percent: "0",
  });

  const refresh = useCallback(async () => {
    if (!company?.id) return;
    setBusy(true); setError("");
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
      setBusy(false);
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
    rows.length === 0 ? <p>{t.empty}</p> : (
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
          </>
        ))}
      </div>
    </section>
  );
}
