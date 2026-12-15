import React, { useCallback, useEffect, useState } from "react";
import {
  getFixedAssets, createFixedAsset, runDepreciation,
  getPayablesReceivables, getSupplierAdvancesOutstanding,
} from "./services/api";

// Enterprise batch 5 (minimal): fixed-asset register (cost,
// accumulated depreciation, NBV), monthly depreciation run, unified
// payables/receivables with aging buckets, and outstanding supplier
// advances. Journals prepared here are drafts posted in General
// Ledger by finance roles.
const labels = {
  ar: {
    title: "الأصول الثابتة والذمم", subtitle: "سجل الأصول والإهلاك والدفعات المقدمة والذمم الدائنة والمدينة",
    code: "الرمز", name: "الاسم", category: "الفئة", cost: "التكلفة",
    accumulated: "الإهلاك المتراكم", nbv: "القيمة الدفترية", status: "الحالة",
    location: "الموقع", create: "تسجيل أصل", refresh: "تحديث",
    depreciate: "تشغيل إهلاك الشهر", empty: "لا توجد أصول بعد",
    payables: "الذمم الدائنة والمدينة", advances: "دفعات الموردين المقدمة المستحقة",
    party: "الطرف", invoice: "الفاتورة", due: "الاستحقاق", bucket: "الفئة العمرية",
    outstanding: "المتبقي", direction: "الاتجاه", error: "تعذر تنفيذ العملية",
    acquisition: "تاريخ الاقتناء", life: "العمر (شهر)", residual: "القيمة المتبقية",
    currency: "العملة", note: "قيود الإهلاك مسودات تُرحّل من دفتر الأستاذ العام",
  },
  en: {
    title: "Fixed assets & payables", subtitle: "Asset register, depreciation, supplier advances and unified payables/receivables",
    code: "Code", name: "Name", category: "Category", cost: "Cost",
    accumulated: "Accumulated depreciation", nbv: "Net book value", status: "Status",
    location: "Location", create: "Register asset", refresh: "Refresh",
    depreciate: "Run monthly depreciation", empty: "No assets yet",
    payables: "Payables & receivables", advances: "Outstanding supplier advances",
    party: "Party", invoice: "Invoice", due: "Due date", bucket: "Aging bucket",
    outstanding: "Outstanding", direction: "Direction", error: "Could not complete the operation",
    acquisition: "Acquisition date", life: "Life (months)", residual: "Residual value",
    currency: "Currency", note: "Depreciation journals are drafts posted in General Ledger",
  },
  fr: {
    title: "Immobilisations et dettes", subtitle: "Registre des actifs, amortissement, avances fournisseurs et dettes/créances unifiées",
    code: "Code", name: "Nom", category: "Catégorie", cost: "Coût",
    accumulated: "Amortissement cumulé", nbv: "Valeur nette comptable", status: "Statut",
    location: "Emplacement", create: "Enregistrer un actif", refresh: "Actualiser",
    depreciate: "Lancer l'amortissement mensuel", empty: "Aucun actif",
    payables: "Dettes et créances", advances: "Avances fournisseurs en cours",
    party: "Tiers", invoice: "Facture", due: "Échéance", bucket: "Tranche d'âge",
    outstanding: "En cours", direction: "Direction", error: "Opération impossible",
    acquisition: "Date d'acquisition", life: "Durée (mois)", residual: "Valeur résiduelle",
    currency: "Devise", note: "Les écritures d'amortissement sont des brouillons validés dans le grand livre",
  },
};

const WRITE_ROLES = ["company_admin", "finance_manager", "accounts_manager"];

export default function FixedAssetsWorkspace({ company, language = "en", userRole }) {
  const t = labels[language] || labels.en;
  const [assets, setAssets] = useState([]);
  const [payables, setPayables] = useState([]);
  const [advances, setAdvances] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [form, setForm] = useState({
    asset_code: "", name: "", category: "", acquisition_date: "",
    acquisition_cost: "", currency: company?.currency || "AED",
    useful_life_months: "60", residual_value: "0", location: "",
  });

  const refresh = useCallback(async () => {
    if (!company?.id) return;
    setBusy(true); setError("");
    try {
      const [assetData, payableData, advanceData] = await Promise.all([
        getFixedAssets(company.id),
        getPayablesReceivables(company.id).catch(() => ({ items: [] })),
        getSupplierAdvancesOutstanding(company.id).catch(() => ({ advances: [] })),
      ]);
      setAssets(assetData?.assets || []);
      setPayables(payableData?.items || []);
      setAdvances(advanceData?.advances || []);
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

  const cell = { padding: "6px 8px", borderBottom: "1px solid rgba(127,127,127,.2)" };
  const now = new Date();

  return (
    <section style={{ display: "grid", gap: 16, padding: 16 }}>
      <header>
        <h2 style={{ margin: 0 }}>{t.title}</h2>
        <p style={{ margin: "4px 0 0" }}>{t.subtitle}</p>
        <p style={{ margin: "4px 0 0", opacity: 0.75 }}>{t.note}</p>
      </header>
      {error && <div role="alert">{error}</div>}

      {WRITE_ROLES.includes(userRole) && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            run(() => createFixedAsset(company.id, {
              ...form,
              useful_life_months: Number(form.useful_life_months),
            }));
          }}
          style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "end" }}
        >
          {[
            ["asset_code", t.code, "text"], ["name", t.name, "text"],
            ["category", t.category, "text"],
            ["acquisition_date", t.acquisition, "date"],
            ["acquisition_cost", t.cost, "number"],
            ["currency", t.currency, "text"],
            ["useful_life_months", t.life, "number"],
            ["residual_value", t.residual, "number"],
            ["location", t.location, "text"],
          ].map(([key, label, type]) => (
            <label key={key} style={{ display: "grid", gap: 4, fontSize: 13 }}>
              <span>{label}</span>
              <input
                type={type} required={key !== "location"} value={form[key]}
                onChange={(e) => setForm({ ...form, [key]: e.target.value })}
              />
            </label>
          ))}
          <button type="submit" disabled={busy}>{t.create}</button>
          <button
            type="button" disabled={busy}
            onClick={() => run(() => runDepreciation(company.id, {
              period_year: now.getFullYear(), period_month: now.getMonth() + 1,
            }))}
          >
            {t.depreciate}
          </button>
          <button type="button" disabled={busy} onClick={refresh}>{t.refresh}</button>
        </form>
      )}

      {assets.length === 0 ? <p>{t.empty}</p> : (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr>
                {[t.code, t.name, t.category, t.location, t.status, t.cost,
                  t.accumulated, t.nbv].map((heading) => (
                  <th key={heading} align="start" style={cell}>{heading}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {assets.map((row) => (
                <tr key={row.id}>
                  <td style={cell}>{row.asset_code}</td>
                  <td style={cell}>{row.name}</td>
                  <td style={cell}>{row.category}</td>
                  <td style={cell}>{row.location || "—"}</td>
                  <td style={cell}>{row.status}</td>
                  <td style={cell}>{row.acquisition_cost} {row.currency}</td>
                  <td style={cell}>{row.accumulated_depreciation} {row.currency}</td>
                  <td style={cell}>{row.net_book_value} {row.currency}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div>
        <h3>{t.payables}</h3>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr>
                {[t.direction, t.party, t.invoice, t.due, t.bucket, t.outstanding]
                  .map((heading) => (
                    <th key={heading} align="start" style={cell}>{heading}</th>
                  ))}
              </tr>
            </thead>
            <tbody>
              {payables.map((row, index) => (
                <tr key={`${row.invoice_id}-${row.installment_id || index}`}>
                  <td style={cell}>{row.direction}</td>
                  <td style={cell}>{row.party_name || "—"}</td>
                  <td style={cell}>{row.invoice_number}</td>
                  <td style={cell}>{row.due_date || "—"}</td>
                  <td style={cell}>{row.bucket} ({row.due_state})</td>
                  <td style={cell}>{row.outstanding} {row.currency}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div>
        <h3>{t.advances}</h3>
        <ul style={{ margin: "4px 0" }}>
          {advances.map((row) => (
            <li key={row.id}>
              {row.reference} — {row.supplier_name || row.supplier_id} —{" "}
              {row.remaining_amount} {row.currency} ({row.bucket})
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
