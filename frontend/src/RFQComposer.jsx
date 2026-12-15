import { useEffect, useState } from "react";
import {
  getSupplierCategories, getSuppliersInCategory, createRFQ, issueRFQ,
  getRFQAgentStatus, getRFQCommunications, getIntegrationReadiness,
} from "./services/api";

export default function RFQComposer({ company, request, language = "en" }) {
  const ar = language === "ar", fr = language === "fr";
  const t = {
    title: ar ? "إنشاء طلب عرض سعر" : fr ? "Créer une demande de prix" : "Create RFQ",
    category: ar ? "فئة الموردين" : fr ? "Catégorie fournisseurs" : "Supplier category",
    suppliers: ar ? "الموردون ضمن الفئة" : fr ? "Fournisseurs de la catégorie" : "Suppliers in category",
    mode: ar ? "طريقة العمل" : fr ? "Mode de traitement" : "Workflow mode",
    manual: ar ? "عادي" : fr ? "Manuel" : "Manual",
    ai: ar ? "بمساعدة فريق الوكلاء الستة" : fr ? "Équipe de 6 agents IA" : "Six-agent AI-assisted team",
    email: ar ? "البريد الإلكتروني (Outlook)" : fr ? "E-mail (Outlook)" : "Email (Outlook)",
    whatsapp: "WhatsApp Business",
    create: ar ? "معاينة RFQ" : fr ? "Prévisualiser" : "Preview RFQ",
    send: ar ? "إرسال الآن" : fr ? "Envoyer maintenant" : "Send RFQ now",
    close: ar ? "إغلاق" : fr ? "Fermer" : "Close",
    noCategories: ar ? "أضف تصنيفات الموردين أولاً من دليل الموردين." : fr ? "Ajoutez d'abord des catégories dans le répertoire fournisseurs." : "Create supplier categories first in the supplier directory.",
    choose: ar ? "اختر الفئة" : fr ? "Choisir une catégorie" : "Choose a category",
    failed: ar ? "تعذر إكمال العملية." : fr ? "Impossible de terminer." : "Could not complete the operation.",
    draft: ar ? "مسودة جاهزة للمراجعة. لم يتم إرسال أي رسالة بعد." : fr ? "Brouillon prêt. Aucun message envoyé." : "Draft ready for review. No messages have been sent yet.",
  };
  const [open, setOpen] = useState(false);
  const [categories, setCategories] = useState([]);
  const [categoryId, setCategoryId] = useState("");
  const [suppliers, setSuppliers] = useState([]);
  const [supplierIds, setSupplierIds] = useState([]);
  const [channels, setChannels] = useState(["email"]);
  const [mode, setMode] = useState("manual");
  const [rfq, setRfq] = useState(null);
  const [logs, setLogs] = useState([]);
  const [agents, setAgents] = useState([]);
  const [readiness, setReadiness] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (!open || !company?.id) return;
    Promise.all([getSupplierCategories(company.id), getIntegrationReadiness(company.id)])
      .then(([data, status]) => { setCategories(Array.isArray(data) ? data : []); setReadiness(status); })
      .catch(e => setError(e.message || t.failed));
  }, [open, company?.id]);
  useEffect(() => {
    if (!categoryId || !company?.id) { setSuppliers([]); setSupplierIds([]); return; }
    setSuppliers([]);
    setSupplierIds([]);
    getSuppliersInCategory(company.id, categoryId).then(data => {
      const rows = Array.isArray(data) ? data : [];
      setSuppliers(rows);
      setSupplierIds(rows.map(item => item.id));
    }).catch(e => setError(e.message || t.failed));
  }, [categoryId, company?.id]);

  async function preview() {
    if (!supplierIds.length || !channels.length || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const created = await createRFQ(company.id, {
        purchase_request_id: request.id,
        title: "RFQ - " + request.request_number,
        description: request.description || (request.items || []).map(x => x.item_description).join(", "),
        project_name: request.project_name || null,
        currency: company.currency || "AED",
        supplier_category_id: categoryId,
        excluded_supplier_ids: suppliers.filter(item => !supplierIds.includes(item.id)).map(item => item.id),
        channels,
        workflow_mode: mode,
      });
      setRfq(created); setNotice(t.draft);
      if (mode === "ai_assisted") {
        const state = await getRFQAgentStatus(company.id, created.id);
        setAgents(state.agents || []);
      }
    } catch (e) { setError(e.message || t.failed); }
    finally { setBusy(false); }
  }
  async function send() {
    if (!rfq || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const sent = await issueRFQ(company.id, rfq.id);
      setRfq(sent);
      const data = await getRFQCommunications(company.id, rfq.id);
      setLogs(Array.isArray(data) ? data : []);
      if (mode === "ai_assisted") {
        const state = await getRFQAgentStatus(company.id, rfq.id);
        setAgents(state.agents || []);
      }
      setNotice(ar ? "تم إصدار RFQ." : fr ? "RFQ émise." : "RFQ issued.");
    } catch (e) {
      setError(e.message || t.failed);
      if (rfq?.id) getRFQCommunications(company.id, rfq.id).then(data => setLogs(Array.isArray(data) ? data : [])).catch(() => {});
    } finally { setBusy(false); }
  }

  return <div style={{ marginTop: 10 }}>
    <button type="button" className="nova-proc-btn" onClick={() => setOpen(v => !v)}>{t.title}</button>
    {open && <div className="nova-proc-panel">
      <h3>{t.title} · {request.request_number}</h3>
      {!rfq ? <>
        <div className="nova-proc-field">
          <label>{t.category}</label>
          <select value={categoryId} onChange={e => setCategoryId(e.target.value)}>
            <option value="">{t.choose}</option>
            {categories.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
        </div>
        {!categories.length && <p className="nova-proc-muted">{t.noCategories}</p>}
        {suppliers.length > 0 && <div className="nova-proc-field" style={{ marginTop: 10 }}>
          <label>{t.suppliers}</label>
          {suppliers.map(x => <label key={x.id} style={{ display: "flex", gap: 8, padding: 5 }}>
            <input type="checkbox" checked={supplierIds.includes(x.id)} onChange={e => setSupplierIds(old => e.target.checked ? [...old, x.id] : old.filter(id => id !== x.id))}/>
            <span>{x.name} · {x.email || "—"} · {x.whatsapp || "—"}</span>
          </label>)}
        </div>}
        <div className="nova-proc-field" style={{ marginTop: 10 }}>
          <label>{t.mode}</label>
          <select value={mode} onChange={e => setMode(e.target.value)}>
            <option value="manual">{t.manual}</option>
            <option value="ai_assisted">{t.ai}</option>
          </select>
        </div>
        {readiness && <p className="nova-proc-muted" style={{ marginTop: 10 }}>
          Outlook: {readiness.outlook?.configured ? "configured" : "not configured"} · WhatsApp: {readiness.whatsapp?.configured ? "configured" : "not configured"} · AI team: {readiness.agents?.configured ? "configured" : "not configured"}
        </p>}
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 10 }}>
          <label><input type="checkbox" checked={channels.includes("email")} onChange={e => setChannels(v => e.target.checked ? [...v, "email"] : v.filter(x => x !== "email"))}/> {t.email}</label>
          <label><input type="checkbox" checked={channels.includes("whatsapp")} onChange={e => setChannels(v => e.target.checked ? [...v, "whatsapp"] : v.filter(x => x !== "whatsapp"))}/> {t.whatsapp}</label>
        </div>
        <div className="nova-proc-bar">
          <button type="button" className="nova-proc-btn primary" disabled={busy || !categoryId || !supplierIds.length || !channels.length} onClick={preview}>{busy ? "…" : t.create}</button>
          <button type="button" className="nova-proc-btn" onClick={() => setOpen(false)}>{t.close}</button>
        </div>
      </> : <>
        <p className="nova-proc-muted">{t.draft}</p>
        <p><strong>{rfq.rfq_number}</strong> · {rfq.title} · {rfq.status}</p>
        <p className="nova-proc-muted">{supplierIds.length} suppliers · {channels.join(", ")} · {mode}</p>
        <div className="nova-proc-preview-section">
          <h4>{ar ? "الأصناف" : fr ? "Articles" : "Requested items"}</h4>
          {(request.items || []).map((line, index) => <p key={line.id || index} className="nova-proc-muted">{line.item_description} · {line.quantity} {line.unit} · {line.specification || "—"}</p>)}
          <h4>{t.suppliers}</h4>
          {suppliers.filter(x => supplierIds.includes(x.id)).map(x => <p key={x.id} className="nova-proc-muted">{x.name} · {x.email || "—"} · {x.whatsapp || x.phone || "—"}</p>)}
        </div>
        {rfq.status === "draft" && <button type="button" className="nova-proc-btn primary" disabled={busy} onClick={send}>{busy ? "…" : t.send}</button>}
        {logs.map(x => <p key={x.id} className="nova-proc-muted">{x.channel} · {x.recipient} · {x.status}{x.error_summary ? " — " + x.error_summary : ""}</p>)}
        {agents.length > 0 && <div><strong>{t.ai}</strong>{agents.map(x => <p key={x.agent_key} className="nova-proc-muted">{x.agent_key.replaceAll("_", " ")} · {x.status}</p>)}</div>}
        <button type="button" className="nova-proc-btn" onClick={() => { setRfq(null); setLogs([]); setAgents([]); setNotice(""); }}>{ar ? "RFQ جديد" : fr ? "Nouvelle RFQ" : "New RFQ"}</button>
      </>}
      {notice && <p role="status" className="nova-proc-muted">{notice}</p>}
      {error && <div className="nova-proc-alert error" role="alert">{error}</div>}
    </div>}
  </div>;
}
