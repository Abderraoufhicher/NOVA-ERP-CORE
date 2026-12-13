import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useEffect, useState } from "react";
import { Mail, Plus, RefreshCw, CheckCircle2, AlertCircle, Trash2, ShieldCheck, Star, Power } from "lucide-react";
import { getEmailSenders, getEmailSenderAudit, createEmailSender, verifyEmailSender, updateEmailSender, deleteEmailSender } from "./services/api";

const labels = {
  ar: { audit:"سجل الإرسال الأخير", recipient:"المستلم", sent:"تم الإرسال", failed:"فشل", date:"التاريخ", rfq:"طلب السعر", title:"إعدادات البريد الإلكتروني", subtitle:"إدارة حتى 20 عنوان إرسال لكل شركة", email:"البريد الإلكتروني", name:"اسم المرسل", assignment:"القسم / الوكيل (اختياري)", add:"إضافة بريد", verify:"تحقق من Brevo", verified:"تم التحقق", pending:"بانتظار التحقق", active:"مفعّل", inactive:"معطّل", default:"البريد الافتراضي", makeDefault:"اجعله افتراضياً", enable:"تفعيل", disable:"تعطيل", remove:"حذف", refresh:"تحديث", note:"بعد إضافة العنوان، افتح رسالة التحقق التي يرسلها Brevo إلى هذا البريد، ثم اضغط «تحقق من Brevo». لا يمكن استخدام العنوان قبل التحقق منه.", empty:"لم تتم إضافة عناوين بعد.", error:"تعذر تنفيذ العملية.", success:"تم تحديث إعدادات البريد.", max:"تم بلوغ الحد الأقصى." },
  fr: { audit:"Historique récent", recipient:"Destinataire", sent:"Envoyé", failed:"Échec", date:"Date", rfq:"Demande de prix", title:"Paramètres e-mail", subtitle:"Jusqu'à 20 adresses par entreprise", email:"Adresse e-mail", name:"Nom de l'expéditeur", assignment:"Service / agent (facultatif)", add:"Ajouter", verify:"Vérifier avec Brevo", verified:"Vérifié", pending:"En attente", active:"Actif", inactive:"Désactivé", default:"Adresse par défaut", makeDefault:"Définir par défaut", enable:"Activer", disable:"Désactiver", remove:"Supprimer", refresh:"Actualiser", note:"Ouvrez l'e-mail de vérification envoyé par Brevo, puis cliquez sur « Vérifier avec Brevo ».", empty:"Aucune adresse ajoutée.", error:"Opération impossible.", success:"Paramètres mis à jour.", max:"Limite atteinte." },
  en: { audit:"Recent delivery history", recipient:"Recipient", sent:"Sent", failed:"Failed", date:"Date", rfq:"RFQ", title:"Email Settings", subtitle:"Manage up to 20 sender addresses per company", email:"Email address", name:"Sender name", assignment:"Department / agent (optional)", add:"Add sender", verify:"Check with Brevo", verified:"Verified", pending:"Pending verification", active:"Active", inactive:"Disabled", default:"Default sender", makeDefault:"Make default", enable:"Enable", disable:"Disable", remove:"Delete", refresh:"Refresh", note:"After adding an address, open the verification email sent by Brevo, then click “Check with Brevo”. An address cannot be used before verification.", empty:"No sender addresses added yet.", error:"The operation could not be completed.", success:"Email settings updated.", max:"Maximum reached." }
};

export default function EmailSendersWorkspace({ company, language = "ar" }) {
  const t = { ...labels.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(labels[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const [items, setItems] = useState([]);
  const [audit, setAudit] = useState([]);
  const [limit, setLimit] = useState(20);
  const [canManage, setCanManage] = useState(false);
  const [email, setEmail] = useState("");
  const [senderName, setSenderName] = useState("");
  const [assignment, setAssignment] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function load() {
    if (!company?.id) return;
    setLoading(true);
    setError("");
    try {
      const [data, auditData] = await Promise.all([getEmailSenders(company.id), getEmailSenderAudit(company.id)]);
      setItems(Array.isArray(data?.items) ? data.items : []);
      setAudit(Array.isArray(auditData) ? auditData : []);
      setLimit(data?.limit || 20);
      setCanManage(Boolean(data?.can_manage));
    } catch (e) { setError(e.message || t.error); }
    finally { setLoading(false); }
  }
  useEffect(() => { load(); }, [company?.id]);

  async function run(action) {
    setSaving(true); setError(""); setNotice("");
    try { await action(); await load(); setNotice(t.success); }
    catch (e) { setError(e.message || t.error); }
    finally { setSaving(false); }
  }
  async function add(event) {
    event.preventDefault();
    await run(async () => {
      await createEmailSender(company.id, { email, sender_name: senderName, assignment_key: assignment });
      setEmail(""); setSenderName(""); setAssignment("");
    });
  }

  const card = { border:"1px solid var(--border,rgba(130,130,150,.22))", borderRadius:12, padding:14, margin:"12px 0" };
  const button = { border:"1px solid var(--border,rgba(130,130,150,.25))", borderRadius:8, padding:"8px 11px", background:"transparent", color:"inherit", cursor:"pointer", display:"inline-flex", alignItems:"center", gap:6, fontSize:12 };
  const field = { display:"flex", flexDirection:"column", gap:6, minWidth:0 };
  const input = { width:"100%", boxSizing:"border-box", padding:10, border:"1px solid var(--border,rgba(130,130,150,.25))", borderRadius:8, background:"var(--surface,transparent)", color:"inherit", fontSize:12 };
  return <section dir={rtl ? "rtl" : "ltr"} style={{padding:18,border:"1px solid var(--border,rgba(130,130,150,.2))",borderRadius:14,background:"var(--surface,transparent)",color:"inherit"}}>
    <div className="nova-email-head" style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:12,flexWrap:"wrap"}}>
      <div><h2 style={{fontSize:17,margin:"0 0 5px"}}><Mail size={18} style={{verticalAlign:"middle"}}/> {(NOVA_MODULE_TITLES[language]?.emailSettings || t.title)}</h2><p style={{fontSize:12,opacity:.7}}>{t.subtitle} · {items.length}/{limit}</p></div>
      <button type="button" style={button} onClick={load} disabled={loading || saving}><RefreshCw size={14}/>{t.refresh}</button>
    </div>
    {error && <p role="alert" style={{padding:10,borderRadius:8,background:"color-mix(in srgb,var(--danger,#c65d6a) 10%,var(--surface,white))",color:"var(--danger,#c65d6a)",fontSize:12}}><AlertCircle size={14}/> {error}</p>}
    {notice && <p role="status" style={{padding:10,borderRadius:8,background:"color-mix(in srgb,var(--success,#258b63) 10%,var(--surface,white))",color:"var(--success,#258b63)",fontSize:12}}><CheckCircle2 size={14}/> {notice}</p>}
    <p style={{fontSize:12,lineHeight:1.7,opacity:.75}}>{t.note}</p>
    {canManage && <form onSubmit={add} style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(190px,1fr))",gap:10,margin:"18px 0"}}>
      <label style={field}>{t.email}<input type="email" value={email} onChange={e=>setEmail(e.target.value)} maxLength={254} required style={input}/></label>
      <label style={field}>{t.name}<input value={senderName} onChange={e=>setSenderName(e.target.value)} minLength={2} maxLength={120} required style={input}/></label>
      <label style={field}>{t.assignment}<input value={assignment} onChange={e=>setAssignment(e.target.value)} maxLength={100} placeholder="rfq / procurement / sales / agent name" style={input}/></label>
      <div style={{display:"flex",alignItems:"end"}}><button type="submit" style={{...button,background:"var(--accent,#7865dc)",color:"#fff"}} disabled={saving || items.length >= limit}><Plus size={14}/>{t.add}</button></div>
    </form>}
    {loading ? <p>...</p> : items.length === 0 ? <p style={{fontSize:12,opacity:.7}}>{t.empty}</p> : items.map(item=><article key={item.id} style={card}>
      <div style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:12,flexWrap:"wrap"}}>
        <div><strong>{item.sender_name}</strong><p style={{fontSize:12,margin:"4px 0"}}>{item.email}</p>{item.assignment_key && <p style={{fontSize:11,opacity:.7,margin:0}}>{t.assignment}: {item.assignment_key}</p>}</div>
        <span style={{fontSize:11,padding:"5px 9px",borderRadius:20,background:"var(--accent-soft,rgba(103,82,213,.1))"}}>{item.verification_status === "verified" ? <><ShieldCheck size={12}/> {t.verified}</> : t.pending}</span>
      </div>
      <div style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:10,flexWrap:"wrap",marginTop:12}}>
        <span style={{fontSize:11}}>{item.is_default ? <><Star size={12}/> {t.default}</> : item.is_active ? t.active : t.inactive}</span>
        {canManage && <div style={{display:"flex",gap:7,flexWrap:"wrap"}}>
          {item.verification_status !== "verified" && <button type="button" style={button} disabled={saving} onClick={()=>run(()=>verifyEmailSender(company.id,item.id))}>{t.verify}</button>}
          {item.verification_status === "verified" && !item.is_default && <button type="button" style={button} disabled={saving} onClick={()=>run(()=>updateEmailSender(company.id,item.id,{is_default:true}))}><Star size={13}/>{t.makeDefault}</button>}
          {item.verification_status === "verified" && !item.is_default && <button type="button" style={button} disabled={saving} onClick={()=>run(()=>updateEmailSender(company.id,item.id,{is_active:!item.is_active}))}><Power size={13}/>{item.is_active ? t.disable : t.enable}</button>}
          {!item.is_default && <button type="button" style={button} disabled={saving} onClick={()=>{if(window.confirm(t.remove+"?")) run(()=>deleteEmailSender(company.id,item.id));}}><Trash2 size={13}/>{t.remove}</button>}
        </div>}
      </div>
    </article>)}
    <div style={{marginTop:24}}><h3 style={{fontSize:14}}>{t.audit}</h3>{audit.length === 0 ? <p style={{fontSize:12,opacity:.7}}>—</p> : audit.map(row=><article key={row.id} style={card}><div style={{display:"flex",justifyContent:"space-between",gap:10,flexWrap:"wrap"}}><strong>{row.rfq_number}</strong><span style={{fontSize:11}}>{row.status === "sent" ? t.sent : t.failed}</span></div><p style={{fontSize:12,margin:"5px 0"}}>{row.sender_email} → {row.recipient_email}</p><p style={{fontSize:11,opacity:.7,margin:0}}>{row.sent_at || row.created_at ? new Date(row.sent_at || row.created_at).toLocaleString() : "—"}</p></article>)}</div>
  </section>;
}
