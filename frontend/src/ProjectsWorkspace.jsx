import React, { useCallback, useEffect, useState } from "react";
import {
  getProjectsDashboard, getProjectDetail, createProject,
  getCostCenters, createCostCenter,
} from "./services/api";

// Enterprise batch 4 (minimal): projects dashboard (contract, budget,
// committed/actual/remaining, completion bars), project detail with
// cost stages + source documents, create project / cost center.
// Profit/revenue fields are only rendered when the API returns them
// (senior roles); the API nulls them for everyone else.
const labels = {
  ar: {
    title: "المشاريع وضبط التكاليف", subtitle: "العقود والميزانيات والتكاليف الفعلية",
    code: "الرمز", name: "المشروع", status: "الحالة", contract: "قيمة العقد",
    budget: "الميزانية المعتمدة", committed: "الملتزم به", actual: "الفعلي",
    remaining: "المتبقي من الميزانية", completion: "الإنجاز",
    revenue: "الإيرادات", profit: "الربح", margin: "الهامش %",
    requested: "المطلوب", received: "المستلم", invoiced: "المفوتر",
    paid: "المدفوع", create: "إنشاء مشروع", refresh: "تحديث",
    empty: "لا توجد مشاريع بعد", error: "تعذر تنفيذ العملية",
    details: "التفاصيل", documents: "المستندات المصدر",
    costCenter: "مركز تكلفة", addCostCenter: "إضافة مركز تكلفة",
    profitRestricted: "الربحية مقيدة للإدارة العليا",
  },
  en: {
    title: "Projects & cost control", subtitle: "Contracts, budgets and actual costs",
    code: "Code", name: "Project", status: "Status", contract: "Contract value",
    budget: "Approved budget", committed: "Committed", actual: "Actual",
    remaining: "Budget remaining", completion: "Completion",
    revenue: "Revenue", profit: "Profit", margin: "Margin %",
    requested: "Requested", received: "Received", invoiced: "Invoiced",
    paid: "Paid", create: "Create project", refresh: "Refresh",
    empty: "No projects yet", error: "Could not complete the operation",
    details: "Details", documents: "Source documents",
    costCenter: "Cost center", addCostCenter: "Add cost center",
    profitRestricted: "Profitability is restricted to senior roles",
  },
  fr: {
    title: "Projets et contrôle des coûts", subtitle: "Contrats, budgets et coûts réels",
    code: "Code", name: "Projet", status: "Statut", contract: "Valeur du contrat",
    budget: "Budget approuvé", committed: "Engagé", actual: "Réel",
    remaining: "Budget restant", completion: "Avancement",
    revenue: "Revenus", profit: "Profit", margin: "Marge %",
    requested: "Demandé", received: "Reçu", invoiced: "Facturé",
    paid: "Payé", create: "Créer un projet", refresh: "Actualiser",
    empty: "Aucun projet", error: "Opération impossible",
    details: "Détails", documents: "Documents sources",
    costCenter: "Centre de coûts", addCostCenter: "Ajouter un centre de coûts",
    profitRestricted: "La rentabilité est réservée aux rôles seniors",
  },
};

const WRITE_ROLES = ["company_admin", "operations_manager", "project_manager"];
const COST_CENTER_ROLES = [
  "company_admin", "general_manager", "finance_manager", "operations_manager",
];

function Bar({ percent, danger }) {
  const value = Math.max(0, Math.min(100, Number(percent) || 0));
  return (
    <div style={{
      height: 8, borderRadius: 4, background: "rgba(127,127,127,.25)",
      minWidth: 90, overflow: "hidden",
    }}>
      <div style={{
        height: "100%", width: `${value}%`,
        background: danger ? "#c0392b" : "#2e7d6b",
      }} />
    </div>
  );
}

export default function ProjectsWorkspace({ company, language = "en", userRole }) {
  const t = labels[language] || labels.en;
  const [dashboard, setDashboard] = useState(null);
  const [detail, setDetail] = useState(null);
  const [costCenters, setCostCenters] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [form, setForm] = useState({
    project_code: "", name: "", contract_value: "0",
    approved_budget: "0", completion_percent: "0",
  });
  const [centerForm, setCenterForm] = useState({ code: "", name: "" });

  const refresh = useCallback(async () => {
    if (!company?.id) return;
    setBusy(true); setError("");
    try {
      const [dash, centers] = await Promise.all([
        getProjectsDashboard(company.id),
        getCostCenters(company.id).catch(() => []),
      ]);
      setDashboard(dash);
      setCostCenters(centers || []);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }, [company?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { refresh(); }, [refresh]);

  async function run(action) {
    setBusy(true); setError("");
    try {
      await action();
      await refresh();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }

  const projects = dashboard?.projects || [];
  const showProfit = projects.some((row) => row.profit !== null);

  const num = (row, key) => `${row[key]} ${row.currency}`;
  const cell = { padding: "6px 8px", borderBottom: "1px solid rgba(127,127,127,.2)" };

  return (
    <section style={{ display: "grid", gap: 16, padding: 16 }}>
      <header>
        <h2 style={{ margin: 0 }}>{t.title}</h2>
        <p style={{ margin: "4px 0 0" }}>{t.subtitle}</p>
        {dashboard?.profit_restricted && (
          <p style={{ margin: "4px 0 0", opacity: 0.75 }}>{t.profitRestricted}</p>
        )}
      </header>
      {error && <div role="alert">{error}</div>}

      {WRITE_ROLES.includes(userRole) && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            run(() => createProject(company.id, { ...form, status: "active" }));
          }}
          style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "end" }}
        >
          {[
            ["project_code", t.code, "text"], ["name", t.name, "text"],
            ["contract_value", t.contract, "number"],
            ["approved_budget", t.budget, "number"],
            ["completion_percent", `${t.completion} %`, "number"],
          ].map(([key, label, type]) => (
            <label key={key} style={{ display: "grid", gap: 4, fontSize: 13 }}>
              <span>{label}</span>
              <input
                type={type} required value={form[key]}
                onChange={(e) => setForm({ ...form, [key]: e.target.value })}
              />
            </label>
          ))}
          <button type="submit" disabled={busy}>{t.create}</button>
          <button type="button" disabled={busy} onClick={refresh}>{t.refresh}</button>
        </form>
      )}

      {projects.length === 0 ? <p>{t.empty}</p> : (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr>
                {[t.code, t.name, t.status, t.contract, t.budget, t.committed,
                  t.actual, t.remaining, t.completion,
                  ...(showProfit ? [t.revenue, t.profit, t.margin] : []), "",
                ].map((heading, index) => (
                  <th key={index} align="start" style={cell}>{heading}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {projects.map((row) => (
                <tr key={row.id}>
                  <td style={cell}>{row.project_code}</td>
                  <td style={cell}>{row.name}</td>
                  <td style={cell}>{row.status}</td>
                  <td style={cell}>{num(row, "contract_value")}</td>
                  <td style={cell}>{num(row, "approved_budget")}</td>
                  <td style={cell}>{num(row, "committed")}</td>
                  <td style={cell}>{num(row, "actual")} ({row.actual_source})</td>
                  <td style={{ ...cell, color: row.over_budget ? "#c0392b" : undefined }}>
                    {num(row, "remaining_budget")}
                  </td>
                  <td style={cell}>
                    <Bar percent={row.completion_percent} />
                    <span>{row.completion_percent}%</span>
                    <Bar
                      percent={row.budget_consumption_percent}
                      danger={row.over_budget}
                    />
                  </td>
                  {showProfit && (
                    <>
                      <td style={cell}>{row.revenue} {row.currency}</td>
                      <td style={cell}>{row.profit} {row.currency}</td>
                      <td style={cell}>{row.margin_percent ?? "—"}</td>
                    </>
                  )}
                  <td style={cell}>
                    <button
                      disabled={busy}
                      onClick={() => run(async () => {
                        setDetail(await getProjectDetail(company.id, row.id));
                      })}
                    >
                      {t.details}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {detail && (
        <div>
          <h3>{detail.project_code} — {detail.name}</h3>
          <p>
            {t.requested}: {detail.costs.requested} · {t.committed}:{" "}
            {detail.costs.committed} · {t.received}: {detail.costs.received} ·{" "}
            {t.invoiced}: {detail.costs.invoiced} · {t.paid}:{" "}
            {detail.costs.paid} · {t.actual}: {detail.costs.actual}{" "}
            ({detail.costs.actual_source}) {detail.currency}
          </p>
          <h4>{t.documents}</h4>
          {Object.entries(detail.documents || {}).map(([kind, docs]) => (
            docs.length > 0 && (
              <div key={kind}>
                <strong>{kind}</strong>
                <ul style={{ margin: "4px 0" }}>
                  {docs.map((doc) => (
                    <li key={doc.id}>
                      {doc.po_number || doc.request_number || doc.invoice_number
                        || doc.order_number || doc.receipt_number || doc.id}
                      {" — "}{doc.status || ""}
                      {doc.total_amount ? ` — ${doc.total_amount} ${doc.currency}` : ""}
                      {doc.estimated_value ? ` — ${doc.estimated_value}` : ""}
                      {doc.value ? ` — ${doc.value}` : ""}
                      {doc.amount ? ` — ${doc.amount} ${doc.currency}` : ""}
                    </li>
                  ))}
                </ul>
              </div>
            )
          ))}
        </div>
      )}

      <div>
        <h3>{t.costCenter}</h3>
        <ul style={{ margin: "4px 0" }}>
          {costCenters.map((center) => (
            <li key={center.id}>{center.code} — {center.name}</li>
          ))}
        </ul>
        {COST_CENTER_ROLES.includes(userRole) && (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              run(() => createCostCenter(company.id, centerForm));
            }}
            style={{ display: "flex", gap: 12, alignItems: "end" }}
          >
            <label style={{ display: "grid", gap: 4, fontSize: 13 }}>
              <span>{t.code}</span>
              <input
                required value={centerForm.code}
                onChange={(e) => setCenterForm({ ...centerForm, code: e.target.value })}
              />
            </label>
            <label style={{ display: "grid", gap: 4, fontSize: 13 }}>
              <span>{t.name}</span>
              <input
                required value={centerForm.name}
                onChange={(e) => setCenterForm({ ...centerForm, name: e.target.value })}
              />
            </label>
            <button type="submit" disabled={busy}>{t.addCostCenter}</button>
          </form>
        )}
      </div>
    </section>
  );
}
