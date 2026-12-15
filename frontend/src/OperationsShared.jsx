import React, { useMemo, useState } from "react";
import { filterRows, paginate, humanize } from "./services/operationsPaths";

// Shared building blocks for the Manufacturing and Customer Service
// workspaces (batch M5). Inline styles + logical CSS properties keep
// the layout RTL-safe, matching the Quality/Sales workspaces.
export const commonLabels = {
  ar: {
    refresh: "تحديث", search: "بحث", loading: "جارٍ التحميل...",
    empty: "لا توجد سجلات", error: "تعذر تنفيذ العملية", saved: "تم الحفظ",
    create: "إنشاء", actions: "الإجراءات", status: "الحالة",
    previous: "السابق", next: "التالي", page: "صفحة", of: "من",
    details: "التفاصيل", close: "إغلاق", reason: "السبب", submit: "تنفيذ",
    choose: "اختر", all: "الكل", name: "الاسم", code: "الرمز",
    quantity: "الكمية", date: "التاريخ", notes: "ملاحظات",
    customer: "العميل", item: "الصنف", warehouse: "المستودع",
    number: "الرقم", priority: "الأولوية", category: "الفئة",
    yes: "نعم", no: "لا", active: "نشط", inactive: "غير نشط",
    version: "الإصدار", required: "مطلوب", optional: "اختياري",
  },
  en: {
    refresh: "Refresh", search: "Search", loading: "Loading...",
    empty: "No records", error: "Could not complete the operation",
    saved: "Saved", create: "Create", actions: "Actions",
    status: "Status", previous: "Previous", next: "Next", page: "Page",
    of: "of", details: "Details", close: "Close", reason: "Reason",
    submit: "Submit", choose: "Select", all: "All", name: "Name",
    code: "Code", quantity: "Quantity", date: "Date", notes: "Notes",
    customer: "Customer", item: "Item", warehouse: "Warehouse",
    number: "Number", priority: "Priority", category: "Category",
    yes: "Yes", no: "No", active: "Active", inactive: "Inactive",
    version: "Version", required: "Required", optional: "Optional",
  },
  fr: {
    refresh: "Actualiser", search: "Rechercher", loading: "Chargement...",
    empty: "Aucun enregistrement", error: "Opération impossible",
    saved: "Enregistré", create: "Créer", actions: "Actions",
    status: "Statut", previous: "Précédent", next: "Suivant",
    page: "Page", of: "sur", details: "Détails", close: "Fermer",
    reason: "Motif", submit: "Valider", choose: "Choisir", all: "Tous",
    name: "Nom", code: "Code", quantity: "Quantité", date: "Date",
    notes: "Notes", customer: "Client", item: "Article",
    warehouse: "Entrepôt", number: "Numéro", priority: "Priorité",
    category: "Catégorie", yes: "Oui", no: "Non", active: "Actif",
    inactive: "Inactif", version: "Version", required: "Requis",
    optional: "Optionnel",
  },
};

export const cellStyle = {
  padding: "6px 8px", borderBottom: "1px solid rgba(127,127,127,.2)",
  textAlign: "start", verticalAlign: "top",
};
export const cardStyle = {
  border: "1px solid rgba(127,127,127,.25)", borderRadius: 10,
  padding: 12, display: "grid", gap: 8,
};
export const formStyle = {
  display: "flex", flexWrap: "wrap", gap: 12, alignItems: "end",
};

export function Field({ label, children }) {
  return (
    <label style={{ display: "grid", gap: 4, fontSize: 13 }}>
      <span>{label}</span>{children}
    </label>
  );
}

export function Badge({ value, tone }) {
  const colors = {
    danger: "#b3261e", warn: "#b26a00", ok: "#1e7d32", info: "#1565c0",
  };
  return (
    <span style={{
      display: "inline-block", padding: "1px 8px", borderRadius: 999,
      border: `1px solid ${colors[tone] || "rgba(127,127,127,.5)"}`,
      color: colors[tone] || "inherit", fontSize: 12, whiteSpace: "nowrap",
    }}>{humanize(value)}</span>
  );
}

export function statusTone(status) {
  if (["blocked", "delayed", "cancelled", "rejected", "broken",
    "breached_first_response", "breached_resolution", "escalated",
    "void"].includes(status)) return "danger";
  if (["at_risk", "waiting_customer", "waiting_internal",
    "pending_resolution_approval", "refund_pending_finance",
    "maintenance", "partially_completed", "partially_produced",
    "partially_delivered", "qc_pending", "awaiting_approval",
    "awaiting_check", "production_required", "partial"].includes(status)) {
    return "warn";
  }
  if (["completed", "closed", "delivered", "ready", "available",
    "active", "resolved", "verified", "met", "on_track"].includes(status)) {
    return "ok";
  }
  return "info";
}

export function Metric({ label, value, hint }) {
  return (
    <div style={{ ...cardStyle, minWidth: 140, flex: "1 1 140px" }}>
      <span style={{ fontSize: 12, opacity: 0.75 }}>{label}</span>
      <strong style={{ fontSize: 22 }}>{value ?? "—"}</strong>
      {hint && <span style={{ fontSize: 12, opacity: 0.75 }}>{hint}</span>}
    </div>
  );
}

export function Tabs({ tabs, active, onChange }) {
  return (
    <div role="tablist" style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
      {tabs.map((tab) => (
        <button key={tab.id} type="button" role="tab"
          aria-selected={active === tab.id}
          onClick={() => onChange(tab.id)}
          style={{
            padding: "6px 12px", borderRadius: 999, cursor: "pointer",
            border: "1px solid rgba(127,127,127,.4)",
            fontWeight: active === tab.id ? 700 : 400,
            background: active === tab.id
              ? "rgba(127,127,127,.18)" : "transparent",
            color: "inherit",
          }}>{tab.label}</button>
      ))}
    </div>
  );
}

// Search + client pagination over an already-fetched list. Server
// filters are applied by callers before handing rows in.
export function DataTable({
  t, rows, columns, searchKeys, rowKey = (row) => row.id,
  emptyText, pageSize = 10, initialSearch = "",
}) {
  const [search, setSearch] = useState(initialSearch);
  const [page, setPage] = useState(1);
  const filtered = useMemo(
    () => filterRows(rows || [], search, searchKeys || []),
    [rows, search, searchKeys]);
  const view = paginate(filtered, page, pageSize);
  return (
    <div style={{ display: "grid", gap: 8 }}>
      {searchKeys && (
        <Field label={t.search}>
          <input type="search" value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
        </Field>
      )}
      <div style={{ overflowX: "auto" }}>
        <table style={{ borderCollapse: "collapse", width: "100%" }}>
          <thead><tr>
            {columns.map((column) => (
              <th key={column.key} style={cellStyle}>{column.label}</th>
            ))}
          </tr></thead>
          <tbody>
            {view.rows.map((row) => (
              <tr key={rowKey(row)}>
                {columns.map((column) => (
                  <td key={column.key} style={cellStyle}>
                    {column.render ? column.render(row)
                      : humanize(row[column.key])}
                  </td>
                ))}
              </tr>
            ))}
            {!view.rows.length && (
              <tr><td style={cellStyle} colSpan={columns.length}>
                {emptyText || t.empty}
              </td></tr>
            )}
          </tbody>
        </table>
      </div>
      {view.totalPages > 1 && (
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <button type="button" disabled={view.page <= 1}
            onClick={() => setPage(view.page - 1)}>{t.previous}</button>
          <span>{t.page} {view.page} {t.of} {view.totalPages}
            {" "}({view.total})</span>
          <button type="button" disabled={view.page >= view.totalPages}
            onClick={() => setPage(view.page + 1)}>{t.next}</button>
        </div>
      )}
    </div>
  );
}

export function KeyValues({ entries }) {
  return (
    <dl style={{
      display: "grid", gap: "4px 16px", margin: 0,
      gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
    }}>
      {entries.filter(([, value]) => value !== null
        && value !== undefined && value !== "").map(([label, value]) => (
        <div key={label}>
          <dt style={{ fontSize: 12, opacity: 0.75 }}>{label}</dt>
          <dd style={{ margin: 0 }}>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export const fmtDate = (value) => (value
  ? String(value).slice(0, 10) : "—");
export const fmtDateTime = (value) => (value
  ? String(value).replace("T", " ").slice(0, 16) : "—");
export const shortId = (value) => (value
  ? String(value).slice(0, 8) : "—");

// Name lookup with id fallback (pickers need sales read; roles
// without it still see stable short ids instead of blanks).
export function nameOf(rows, id, render) {
  if (!id) return "—";
  const row = (rows || []).find((entry) => String(entry.id) === String(id));
  return row ? render(row) : shortId(id);
}
