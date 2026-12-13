import React, { useCallback, useEffect, useState } from "react";
import {
  getQualityInspections, createQualityInspection,
  getQualityHolds, getQualityTrends, getQualityNcrs,
} from "./services/api";

// Enterprise batch 6 (minimal): quality inspection register with
// draft creation, active quarantine holds, open NCRs and monthly
// pass-rate trends. Completion/disposition stay API-driven here;
// the server enforces quality roles regardless of this UI.
const labels = {
  ar: {
    title: "إدارة الجودة", subtitle: "الفحوصات والحجز الصحي وتقارير عدم المطابقة واتجاهات النجاح",
    number: "رقم الفحص", type: "النوع", status: "الحالة", inspected: "المفحوص",
    accepted: "المقبول", rejected: "المرفوض", disposition: "التصرف",
    create: "إنشاء فحص مسودة", refresh: "تحديث", empty: "لا توجد فحوصات بعد",
    holds: "الحجز الصحي النشط", ncrs: "تقارير عدم المطابقة", trends: "اتجاهات الجودة",
    supplier: "المورد", month: "الشهر", passRate: "نسبة النجاح", quantity: "الكمية",
    severity: "الخطورة", error: "تعذر تنفيذ العملية",
    note: "الكمية المرفوضة المحجوزة لا يمكن حجزها أو تسليمها للمبيعات حتى يتصرف مدير الجودة",
  },
  en: {
    title: "Quality management", subtitle: "Inspections, quarantine holds, NCRs and pass-rate trends",
    number: "Inspection no.", type: "Type", status: "Status", inspected: "Inspected",
    accepted: "Accepted", rejected: "Rejected", disposition: "Disposition",
    create: "Create draft inspection", refresh: "Refresh", empty: "No inspections yet",
    holds: "Active quarantine holds", ncrs: "Nonconformance reports", trends: "Quality trends",
    supplier: "Supplier", month: "Month", passRate: "Pass rate", quantity: "Quantity",
    severity: "Severity", error: "Could not complete the operation",
    note: "Quarantined rejected quantity cannot be reserved or delivered until a quality manager disposition",
  },
  fr: {
    title: "Gestion de la qualité", subtitle: "Inspections, quarantaines, NCR et tendances de réussite",
    number: "N° d'inspection", type: "Type", status: "Statut", inspected: "Inspecté",
    accepted: "Accepté", rejected: "Rejeté", disposition: "Disposition",
    create: "Créer une inspection brouillon", refresh: "Actualiser", empty: "Aucune inspection",
    holds: "Quarantaines actives", ncrs: "Rapports de non-conformité", trends: "Tendances qualité",
    supplier: "Fournisseur", month: "Mois", passRate: "Taux de réussite", quantity: "Quantité",
    severity: "Gravité", error: "Opération impossible",
    note: "La quantité rejetée en quarantaine ne peut être réservée ni livrée sans disposition du responsable qualité",
  },
};

const WRITE_ROLES = ["company_admin", "quality_manager", "quality_user",
  "warehouse_manager", "warehouse_user"];
const TYPES = ["goods_receipt", "supplier", "product", "service"];

export default function QualityWorkspace({ company, language = "en", userRole }) {
  const t = labels[language] || labels.en;
  const [inspections, setInspections] = useState([]);
  const [holds, setHolds] = useState([]);
  const [ncrs, setNcrs] = useState([]);
  const [trends, setTrends] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [form, setForm] = useState({
    inspection_number: "", inspection_type: "goods_receipt",
    inspected_quantity: "0", unit: "",
  });

  const refresh = useCallback(async () => {
    if (!company?.id) return;
    setBusy(true); setError("");
    try {
      const [inspectionData, holdData, ncrData, trendData] = await Promise.all([
        getQualityInspections(company.id),
        getQualityHolds(company.id, "active").catch(() => []),
        getQualityNcrs(company.id).catch(() => []),
        getQualityTrends(company.id).catch(() => ({ trends: [] })),
      ]);
      setInspections(Array.isArray(inspectionData) ? inspectionData : []);
      setHolds(Array.isArray(holdData) ? holdData : []);
      setNcrs(Array.isArray(ncrData) ? ncrData : []);
      setTrends(trendData?.trends || []);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }, [company?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { refresh(); }, [refresh]);

  async function submit(event) {
    event.preventDefault();
    setBusy(true); setError("");
    try {
      await createQualityInspection(company.id, {
        ...form, unit: form.unit || null,
      });
      setForm({ ...form, inspection_number: "" });
      await refresh();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }

  const cell = { padding: "6px 8px", borderBottom: "1px solid rgba(127,127,127,.2)" };
  const warehouseOnly = ["warehouse_manager", "warehouse_user"].includes(userRole);

  return (
    <section style={{ display: "grid", gap: 16, padding: 16 }}>
      <header>
        <h2 style={{ margin: 0 }}>{t.title}</h2>
        <p style={{ margin: "4px 0 0" }}>{t.subtitle}</p>
        <p style={{ margin: "4px 0 0", opacity: 0.75 }}>{t.note}</p>
      </header>
      {error && <div role="alert">{error}</div>}
      <div>
        <button type="button" onClick={refresh} disabled={busy}>{t.refresh}</button>
      </div>

      {WRITE_ROLES.includes(userRole) && (
        <form onSubmit={submit}
          style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "end" }}>
          <label>{t.number}
            <input required value={form.inspection_number}
              onChange={(e) => setForm({ ...form, inspection_number: e.target.value })} />
          </label>
          <label>{t.type}
            <select value={form.inspection_type} disabled={warehouseOnly}
              onChange={(e) => setForm({ ...form, inspection_type: e.target.value })}>
              {(warehouseOnly ? ["goods_receipt"] : TYPES).map((type) => (
                <option key={type} value={type}>{type}</option>
              ))}
            </select>
          </label>
          <label>{t.inspected}
            <input type="number" min="0" step="any" value={form.inspected_quantity}
              onChange={(e) => setForm({ ...form, inspected_quantity: e.target.value })} />
          </label>
          <button type="submit" disabled={busy}>{t.create}</button>
        </form>
      )}

      <table style={{ borderCollapse: "collapse", width: "100%" }}>
        <thead><tr>
          {[t.number, t.type, t.status, t.inspected, t.accepted, t.rejected, t.disposition]
            .map((heading) => <th key={heading} style={{ ...cell, textAlign: "start" }}>{heading}</th>)}
        </tr></thead>
        <tbody>
          {inspections.map((row) => (
            <tr key={row.id}>
              <td style={cell}>{row.inspection_number}</td>
              <td style={cell}>{row.inspection_type}</td>
              <td style={cell}>{row.status}</td>
              <td style={cell}>{row.inspected_quantity}</td>
              <td style={cell}>{row.accepted_quantity}</td>
              <td style={cell}>{row.rejected_quantity}</td>
              <td style={cell}>{row.disposition || "—"}</td>
            </tr>
          ))}
          {!inspections.length && (
            <tr><td style={cell} colSpan={7}>{t.empty}</td></tr>
          )}
        </tbody>
      </table>

      <h3 style={{ margin: 0 }}>{t.holds} ({holds.length})</h3>
      <ul style={{ margin: 0 }}>
        {holds.map((hold) => (
          <li key={hold.id}>{hold.quantity} — {hold.reason || hold.status}</li>
        ))}
      </ul>

      <h3 style={{ margin: 0 }}>{t.ncrs} ({ncrs.length})</h3>
      <ul style={{ margin: 0 }}>
        {ncrs.map((ncr) => (
          <li key={ncr.id}>
            {ncr.ncr_number} — {t.severity}: {ncr.severity} — {ncr.status}
            {" "}({(ncr.capa_actions || []).length} CAPA)
          </li>
        ))}
      </ul>

      <h3 style={{ margin: 0 }}>{t.trends}</h3>
      <table style={{ borderCollapse: "collapse", width: "100%" }}>
        <thead><tr>
          {[t.supplier, t.month, t.passRate, t.rejected]
            .map((heading) => <th key={heading} style={{ ...cell, textAlign: "start" }}>{heading}</th>)}
        </tr></thead>
        <tbody>
          {trends.map((row) => (
            <tr key={`${row.supplier_id}-${row.month}`}>
              <td style={cell}>{row.supplier_name || "—"}</td>
              <td style={cell}>{row.month}</td>
              <td style={cell}>{row.passed}/{row.total} ({row.pass_rate_percent}%)</td>
              <td style={cell}>{row.rejected_quantity}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
