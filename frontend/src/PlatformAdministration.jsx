import { useEffect, useState } from "react";
import { ShieldCheck, Plus, RefreshCw, UserX } from "lucide-react";
import { getPlatformAdminPermissions, getPlatformAdministrators, grantPlatformAdministrator, revokePlatformAdministrator, getPlatformCompanyRegistrationRequests, decidePlatformCompanyRegistration } from "./services/api";

export default function PlatformAdministration({ language = "en" }) {
  const ar = language === "ar", fr = language === "fr";
  const tr = (a, f, e) => ar ? a : fr ? f : e;
  const [registrations, setRegistrations] = useState([]);
  const [permissions, setPermissions] = useState([]);
  const [admins, setAdmins] = useState([]);
  const [email, setEmail] = useState("");
  const [scopes, setScopes] = useState([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const refresh = async () => {
    const [r, p, a] = await Promise.all([getPlatformCompanyRegistrationRequests(), getPlatformAdminPermissions(), getPlatformAdministrators()]);
    setRegistrations(r); setPermissions(p); setAdmins(a);
  };
  useEffect(() => { refresh().catch(e => setError(e.message)); }, []);
  const decideRegistration = async (companyId, decision) => {
    const reason = decision === "reject" ? (window.prompt(tr("سبب الرفض (اختياري)","Motif du refus (facultatif)","Rejection reason (optional)") ) || "") : "";
    if (decision === "reject" && !window.confirm(tr("تأكيد رفض طلب الشركة؟","Confirmer le refus de cette demande ?","Confirm rejecting this company request?"))) return;
    if (decision === "approve" && !window.confirm(tr("تأكيد قبول الشركة وتفعيل حسابها؟","Confirmer l’approbation et l’activation de cette société ?","Approve this company and activate its account?"))) return;
    setBusy(true); setError(""); setMessage("");
    try { const result = await decidePlatformCompanyRegistration(companyId, decision, reason); await refresh(); setMessage(result.message || tr("تم تحديث الطلب.","Demande mise à jour.","Request updated.")); }
    catch(e) { setError(e.message); } finally { setBusy(false); }
  };
  const toggle = key => setScopes(old => old.includes(key) ? old.filter(x => x !== key) : [...old, key]);
  const submit = async event => {
    event.preventDefault(); setBusy(true); setError(""); setMessage("");
    try {
      await grantPlatformAdministrator(email, scopes);
      setEmail(""); setScopes([]); await refresh();
      setMessage(tr("تم منح الصلاحيات المحددة بنجاح.","Les autorisations sélectionnées ont été accordées.","Selected permissions granted."));
    } catch(e) { setError(e.message); } finally { setBusy(false); }
  };
  const revoke = async id => {
    if (!window.confirm(tr("هل تريد سحب صلاحيات هذا المسؤول؟","Révoquer les droits de cet administrateur ?","Revoke this administrator's access?"))) return;
    setBusy(true); setError("");
    try { await revokePlatformAdministrator(id); await refresh(); }
    catch(e) { setError(e.message); } finally { setBusy(false); }
  };
  return <section className="nova-platform-admin-panel" style={{margin:"18px 0",padding:20,border:"1px solid var(--border)",borderRadius:14,background:"var(--surface)",color:"var(--text)"}}>
    <div style={{display:"flex",alignItems:"center",gap:10,marginBottom:8}}><ShieldCheck size={22}/><h2 style={{margin:0,fontSize:18}}>{tr("إدارة مسؤولي المنصة","Administration des administrateurs","Platform Administration")}</h2></div>
    <p style={{color:"var(--muted)",fontSize:13,marginTop:0}}>{tr("امنح صلاحيات محددة لحسابات NOVA الموثقة. لا تمنح هذه الصلاحيات ملكية المنصة أو وصولاً إلى بيانات المشتريات داخل الشركات.","Accordez des droits précis aux comptes NOVA vérifiés. Cela ne donne ni la propriété de la plateforme ni l'accès aux données d'achat des entreprises.","Grant selected permissions to verified NOVA accounts. This does not grant platform ownership or access to company procurement data.")}</p>
    <div style={{margin:"14px 0 22px",padding:14,border:"1px solid var(--border)",borderRadius:12,background:"var(--surface-2)"}}>
      <div style={{display:"flex",alignItems:"center",justifyContent:"space-between",gap:10,flexWrap:"wrap"}}>
        <h3 style={{margin:0,fontSize:16}}>{tr("طلبات إنشاء الشركات","Demandes de création d’entreprise","Company registration requests")}</h3>
        <span style={{fontSize:12,color:"var(--muted)"}}>{registrations.length} {tr("طلبات معلقة","en attente","pending")}</span>
      </div>
      {!registrations.length ? <p style={{fontSize:13,color:"var(--muted)"}}>{tr("لا توجد طلبات إنشاء شركات معلقة حالياً.","Aucune demande de création en attente.","There are no pending company registration requests.")}</p> :
        <div style={{display:"grid",gap:10,marginTop:12}}>
          {registrations.map(r=><article key={r.company_id} style={{padding:13,border:"1px solid var(--border)",borderRadius:10,background:"var(--surface)",display:"grid",gap:7}}>
            <div style={{display:"flex",justifyContent:"space-between",gap:10,flexWrap:"wrap"}}><strong>{tr("طلب تسجيل معرّف","Demande d’inscription identifiée","Registration request reference")}</strong><span style={{fontSize:11,color:"var(--muted)"}}>{r.submitted_at ? new Date(r.submitted_at).toLocaleString() : ""}</span></div>
            <div style={{fontSize:12,color:"var(--muted)"}}>{tr("المعرّف الداخلي للطلب","Référence interne de la demande","Internal request reference")}: {r.company_id}</div>
            <div style={{display:"flex",gap:8,flexWrap:"wrap",marginTop:4}}>
              <button type="button" disabled={busy} className="submit-button" onClick={()=>decideRegistration(r.company_id,"approve")}>{tr("قبول وتفعيل الشركة","Approuver et activer","Approve & activate")}</button>
              <button type="button" disabled={busy} className="nova-menu-action" onClick={()=>decideRegistration(r.company_id,"reject")}>{tr("رفض الطلب","Refuser","Reject request")}</button>
            </div>
          </article>)}
        </div>}
    </div>
    <form onSubmit={submit} style={{display:"grid",gap:12}}>
      <label style={{display:"grid",gap:5,fontSize:13}}>{tr("البريد الإلكتروني لحساب NOVA الموجود","E-mail du compte NOVA existant","Existing NOVA account email")}<input type="email" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="admin@example.com" style={{padding:10,borderRadius:8,border:"1px solid var(--border)",background:"var(--surface-2)",color:"var(--text)"}}/></label>
      <strong style={{fontSize:13}}>{tr("الصلاحيات التي تريد منحها","Autorisations à accorder","Permissions to grant")}</strong>
      <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(220px,1fr))",gap:8}}>
        {permissions.map(p=><label key={p.key} style={{display:"flex",alignItems:"center",gap:8,padding:9,border:"1px solid var(--border)",borderRadius:8,fontSize:13}}><input type="checkbox" checked={scopes.includes(p.key)} onChange={()=>toggle(p.key)}/>{p.label}</label>)}
      </div>
      <button disabled={busy || !email.trim() || !scopes.length} className="submit-button" type="submit"><Plus size={16}/>{tr("منح الصلاحيات","Accorder les droits","Grant permissions")}</button>
    </form>
    {message && <p role="status" style={{color:"var(--success)"}}>{message}</p>}
    {error && <p role="alert" style={{color:"var(--danger)"}}>{error}</p>}
    <div style={{display:"flex",alignItems:"center",justifyContent:"space-between",gap:8,marginTop:20}}>
      <h3 style={{fontSize:15,margin:0}}>{tr("المسؤولون المفوضون","Administrateurs délégués","Delegated administrators")}</h3>
      <button type="button" onClick={()=>refresh().catch(e=>setError(e.message))} disabled={busy} className="nova-menu-action"><RefreshCw size={15}/>{tr("تحديث","Actualiser","Refresh")}</button>
    </div>
    {!admins.length ? <p style={{fontSize:13,color:"var(--muted)"}}>{tr("لا يوجد مسؤولون مفوضون حالياً.","Aucun administrateur délégué pour le moment.","No delegated administrators yet.")}</p> :
      <div style={{display:"grid",gap:9,marginTop:10}}>
        {admins.map(a=><div key={a.id} style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:12,padding:12,border:"1px solid var(--border)",borderRadius:10}}>
          <div style={{minWidth:0,display:"grid",gap:4}}><strong>{a.full_name || a.email}</strong><span style={{fontSize:12,color:"var(--muted)"}}>{a.email}</span><span style={{fontSize:12}}>{a.scopes.map(k=>permissions.find(p=>p.key===k)?.label || k).join(" · ")}</span><span style={{fontSize:11,color:a.is_active?"var(--success)":"var(--danger)"}}>{a.is_active?tr("نشط","Actif","Active"):tr("ملغى","Révoqué","Revoked")}</span></div>
          {a.is_active && <button type="button" onClick={()=>revoke(a.id)} disabled={busy} title={tr("سحب الصلاحيات","Révoquer les droits","Revoke access")} className="nova-menu-action"><UserX size={16}/>{tr("سحب","Révoquer","Revoke")}</button>}
        </div>)}
      </div>}
  </section>;
}
