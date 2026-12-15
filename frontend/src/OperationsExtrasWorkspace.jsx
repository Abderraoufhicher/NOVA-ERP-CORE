import { useCallback, useEffect, useState } from "react";
import {
  changePassword, convertUnit, createSignatory, getAuditEvents,
  getDocumentSignatures, getQualityCertificates, getSalesReplenishments,
  getSignatories, getUnitsOfMeasure, lookupPurchaseOrder,
  receivePurchaseOrderByNumber,
} from "./services/api.js";

const L = {
  ar: { title: "عمليات إضافية", audit: "سجل التدقيق", signatories: "الموقّعون المعتمدون", signatures: "توقيعات المستندات", units: "وحدات القياس", certificates: "شهادات الجودة", replenishments: "طلبات التجديد من المبيعات", receive: "استلام برقم أمر الشراء", password: "تغيير كلمة المرور", lookup: "بحث", receiveAll: "استلام كل المتبقي", current: "الحالية", next: "الجديدة", change: "تغيير", add: "إضافة موقّع", empty: "لا سجلات", loading: "جارٍ التحميل…", convert: "تحويل", qty: "الكمية", from: "من", to: "إلى" },
  fr: { title: "Opérations complémentaires", audit: "Journal d'audit", signatories: "Signataires autorisés", signatures: "Signatures de documents", units: "Unités de mesure", certificates: "Certificats qualité", replenishments: "Réapprovisionnements ventes", receive: "Réception par n° de commande", password: "Changer le mot de passe", lookup: "Rechercher", receiveAll: "Tout recevoir", current: "Actuel", next: "Nouveau", change: "Changer", add: "Ajouter un signataire", empty: "Aucun enregistrement", loading: "Chargement…", convert: "Convertir", qty: "Quantité", from: "De", to: "Vers" },
  en: { title: "Operations Extras", audit: "Audit events", signatories: "Authorized signatories", signatures: "Document signatures", units: "Units of measure", certificates: "Quality certificates", replenishments: "Sales replenishments", receive: "Receive by PO number", password: "Change password", lookup: "Look up", receiveAll: "Receive all remaining", current: "Current", next: "New", change: "Change", add: "Add signatory", empty: "No records", loading: "Loading…", convert: "Convert", qty: "Quantity", from: "From", to: "To" },
};

function Panel({ title, rows, error, loading, empty }) {
  return (
    <section className="nova-card">
      <h3>{title}</h3>
      {loading ? <p>{empty === undefined ? "" : ""}…</p> : error ? <p role="alert">{error}</p>
        : !rows?.length ? <p>{empty}</p>
        : <div style={{ overflowX: "auto" }}><table><tbody>
            {rows.slice(0, 50).map((r, i) => (
              <tr key={r.id ?? i}>{Object.entries(r).filter(([, v]) => v === null || ["string", "number", "boolean"].includes(typeof v)).slice(0, 6).map(([k, v]) => <td key={k}><strong>{k}:</strong> {String(v ?? "—")}</td>)}</tr>
            ))}
          </tbody></table></div>}
    </section>
  );
}

export default function OperationsExtrasWorkspace({ company, language = "en", userRole = null }) {
  // Backend gates: audit-events is company_admin/internal_auditor
  // only, signatory creation is company_admin only, and receiving
  // goods needs an inventory write role. Nav-visible roles outside
  // those sets (company_admin_limited, general_manager,
  // operations_manager, internal_auditor) must not load error panels
  // or see forms that can only 403.
  const canViewAudit = ["company_admin", "internal_auditor"].includes(userRole);
  const canCreateSignatory = userRole === "company_admin";
  const canReceive = ["company_admin", "procurement_manager", "procurement_user", "warehouse_manager", "warehouse_user", "operations_manager"].includes(userRole);
  const t = L[language] || L.en;
  const [data, setData] = useState({});
  const [errors, setErrors] = useState({});
  const [loading, setLoading] = useState(true);
  const [po, setPo] = useState(""); const [poResult, setPoResult] = useState(null);
  const [pw, setPw] = useState({ current: "", next: "" }); const [msg, setMsg] = useState("");
  const [sig, setSig] = useState({ user_id: "", display_name: "" });
  const [conv, setConv] = useState({ quantity: "1", from_unit: "", to_unit: "" }); const [convResult, setConvResult] = useState(null);
  const cid = company?.id;

  const load = useCallback(async () => {
    if (!cid) return;
    setLoading(true);
    const jobs = { ...(canViewAudit ? { audit: getAuditEvents } : {}), signatories: getSignatories, signatures: getDocumentSignatures, units: getUnitsOfMeasure, certificates: getQualityCertificates, replenishments: getSalesReplenishments };
    const next = {}; const errs = {};
    await Promise.all(Object.entries(jobs).map(async ([k, fn]) => {
      try { const r = await fn(cid); next[k] = Array.isArray(r) ? r : (r?.items || []); }
      catch (e) { errs[k] = e.message; next[k] = []; }
    }));
    setData(next); setErrors(errs); setLoading(false);
  }, [cid, canViewAudit]);
  useEffect(() => { load(); }, [load]);

  async function act(fn, ok) { setMsg(""); try { const r = await fn(); setMsg(ok); return r; } catch (e) { setMsg(e.message); } }

  return (
    <div dir={language === "ar" ? "rtl" : "ltr"}>
      <h2>{t.title}</h2>
      {msg && <p role="status">{msg}</p>}
      {canViewAudit && <Panel title={t.audit} rows={data.audit} error={errors.audit} loading={loading} empty={t.empty} />}
      <Panel title={t.signatories} rows={data.signatories} error={errors.signatories} loading={loading} empty={t.empty} />
      {canCreateSignatory && <form onSubmit={async (e) => { e.preventDefault(); await act(() => createSignatory(cid, { user_id: Number(sig.user_id), display_name: sig.display_name }), "✓"); load(); }}>
        <input required placeholder="user_id" inputMode="numeric" value={sig.user_id} onChange={(e) => setSig({ ...sig, user_id: e.target.value })} />
        <input required placeholder="display_name" value={sig.display_name} onChange={(e) => setSig({ ...sig, display_name: e.target.value })} />
        <button type="submit">{t.add}</button>
      </form>}
      <Panel title={t.signatures} rows={data.signatures} error={errors.signatures} loading={loading} empty={t.empty} />
      <Panel title={t.units} rows={data.units} error={errors.units} loading={loading} empty={t.empty} />
      <form onSubmit={async (e) => { e.preventDefault(); setConvResult(await act(() => convertUnit(cid, { quantity: Number(conv.quantity), from_unit: conv.from_unit, to_unit: conv.to_unit }), "✓")); }}>
        <input aria-label={t.qty} value={conv.quantity} onChange={(e) => setConv({ ...conv, quantity: e.target.value })} />
        <input aria-label={t.from} required value={conv.from_unit} onChange={(e) => setConv({ ...conv, from_unit: e.target.value })} />
        <input aria-label={t.to} required value={conv.to_unit} onChange={(e) => setConv({ ...conv, to_unit: e.target.value })} />
        <button type="submit">{t.convert}</button>
        {convResult && <span>{JSON.stringify(convResult)}</span>}
      </form>
      <Panel title={t.certificates} rows={data.certificates} error={errors.certificates} loading={loading} empty={t.empty} />
      <Panel title={t.replenishments} rows={data.replenishments} error={errors.replenishments} loading={loading} empty={t.empty} />
      <section className="nova-card"><h3>{t.receive}</h3>
        <input value={po} onChange={(e) => setPo(e.target.value)} placeholder="PO-…" />
        <button onClick={async () => setPoResult(await act(() => lookupPurchaseOrder(cid, po), "✓"))}>{t.lookup}</button>
        {canReceive && <button onClick={async () => { await act(() => receivePurchaseOrderByNumber(cid, { po_number: po, receive_all_remaining: true }), "✓"); }}>{t.receiveAll}</button>}
        {poResult && <pre style={{ overflowX: "auto" }}>{JSON.stringify(poResult, null, 2).slice(0, 3000)}</pre>}
      </section>
      <section className="nova-card"><h3>{t.password}</h3>
        <form onSubmit={async (e) => { e.preventDefault(); await act(() => changePassword(pw.current, pw.next), "✓"); setPw({ current: "", next: "" }); }}>
          <input type="password" required placeholder={t.current} value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} />
          <input type="password" required placeholder={t.next} value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} />
          <button type="submit">{t.change}</button>
        </form>
      </section>
    </div>
  );
}
