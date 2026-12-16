import { useEffect, useState } from "react";
import { ShieldCheck, UserPlus, RefreshCw, UserX, Shield } from "lucide-react";
import { getCompanyMembers, addCompanyMember, updateMemberRole, deactivateMember, updateMemberAwardPermission, getMemberPermissionAudit } from "./services/api";
import EInvoicingSettingsPanel from "./EInvoicingSettingsPanel";

const ROLE_OPTIONS = ["company_admin_limited","procurement_manager","procurement_user","requester","viewer","accounts_manager","accounts_clerk","hr_manager"];

export default function CompanyAdministration({ company, language = "en", userRole = "viewer", currentUserId = null }) {
  const ar = language === "ar", fr = language === "fr";
  const tr = (a,f,e) => ar ? a : fr ? f : e;
  const fullAdmin = userRole === "company_admin";
  const canManageMemberships = ["company_admin", "company_admin_limited"].includes(userRole);
  const canManageEInvoicing = ["company_admin", "finance_manager"].includes(userRole);
  const canViewEInvoicing = ["company_admin", "finance_manager", "accounts_manager", "accounts_clerk", "general_manager", "internal_auditor"].includes(userRole);
  const canManageAwards = ["company_admin", "procurement_manager"].includes(userRole);
  const [members,setMembers] = useState([]);
  const [permissionAudit,setPermissionAudit] = useState([]);
  const [email,setEmail] = useState("");
  const [role,setRole] = useState("requester");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const label = key => ({
    company_admin:tr("مالك/مدير الشركة","Propriétaire / administrateur","Company Owner/Admin"),
    company_admin_limited:tr("مسؤول شركة بصلاحيات محدودة","Administrateur avec droits limités","Limited Company Admin"),
    procurement_manager:tr("مدير المشتريات","Responsable achats","Procurement Manager"),
    procurement_user:tr("مستخدم المشتريات","Utilisateur achats","Procurement User"),
    requester:tr("مقدم طلبات","Demandeur","Requester"),
    viewer:tr("مشاهد","Lecteur","Viewer"),
    accounts_manager:tr("مدير الحسابات","Responsable comptable","Accounts Manager"),
    accounts_clerk:tr("موظف الحسابات","Comptable","Accounts Clerk"),
    hr_manager:tr("مدير الموارد البشرية","Responsable RH","HR Manager")
  })[key] || key;
  const refresh = async () => {
    const rows = await getCompanyMembers(company.id);
    setMembers(Array.isArray(rows) ? rows : []);
    if (canManageAwards) {
      try { const audit = await getMemberPermissionAudit(company.id); setPermissionAudit(Array.isArray(audit) ? audit : []); }
      catch { setPermissionAudit([]); }
    }
  };
  useEffect(() => { if(company?.id && canManageMemberships) refresh().catch(e=>setError(e.message)); }, [company?.id, canManageMemberships]);
  const submit = async e => {
    e.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      await addCompanyMember(company.id,{email,role});
      setEmail(""); setRole("requester"); await refresh();
      setNotice(tr("تمت إضافة العضو إلى الشركة.","Le membre a été ajouté à l’entreprise.","Member added to the company."));
    } catch(e) { setError(e.message); } finally { setBusy(false); }
  };
  const changeRole = async (member,next) => {
    if(next===member.role) return;
    setBusy(true); setError(""); setNotice("");
    try { await updateMemberRole(company.id,member.id,next); await refresh(); }
    catch(e) { setError(e.message); } finally { setBusy(false); }
  };
  const changeAwardPermission = async (member, enabled) => {
    setBusy(true); setError(""); setNotice("");
    try {
      await updateMemberAwardPermission(company.id, member.id, enabled);
      await refresh();
      setNotice(tr("تم تحديث صلاحية اعتماد الترسية.", "Autorisation d’approbation mise à jour.", "Award approval permission updated."));
    } catch(e) { setError(e.message); }
    finally { setBusy(false); }
  };
  const remove = async member => {
    if(!window.confirm(tr("هل تريد تعطيل وصول هذا المستخدم إلى الشركة؟","Désactiver l’accès de cet utilisateur à l’entreprise ?","Deactivate this user's access to the company?"))) return;
    setBusy(true); setError(""); setNotice("");
    try { await deactivateMember(company.id,member.id); await refresh(); }
    catch(e) { setError(e.message); } finally { setBusy(false); }
  };
  return <section style={{display:"grid",gap:16,color:"var(--text)"}}>
    <header style={{display:"flex",alignItems:"center",gap:10}}>
      <ShieldCheck size={24}/><div><h2 style={{margin:0,fontSize:20}}>{tr("إدارة الشركة","Administration de l’entreprise","Company Administration")}</h2><p style={{margin:"4px 0 0",color:"var(--muted)",fontSize:13}}>{company.name}</p></div>
    </header>
    {canViewEInvoicing && <EInvoicingSettingsPanel company={company} language={language} canManage={canManageEInvoicing} />}
    {canManageMemberships && <>
    <div style={{padding:14,border:"1px solid var(--border)",borderRadius:12,background:"var(--surface-2)",fontSize:13,lineHeight:1.7}}>
      <strong>{tr("إدارة المسؤولين والصلاحيات","Gestion des administrateurs et des autorisations","Administrators & permissions")}</strong><br/>
      {tr("يمكن لمالك الشركة إضافة مسؤولين محدودي الصلاحيات. لا يمكنهم منح ملكية الشركة أو إدارة صلاحيات المسؤولين الآخرين أو الوصول إلى شركات أخرى.","Le propriétaire peut ajouter des administrateurs aux droits limités. Ils ne peuvent pas attribuer la propriété ni gérer les autres administrateurs ou accéder à d’autres entreprises.","The company owner can add limited administrators. They cannot grant company ownership, manage other administrators, or access other companies.")}
    </div>
    <form onSubmit={submit} style={{display:"grid",gap:10,padding:16,border:"1px solid var(--border)",borderRadius:12,background:"var(--surface)"}}>
      <h3 style={{margin:0,fontSize:16}}><UserPlus size={17} style={{verticalAlign:"middle",marginInlineEnd:7}}/>{tr("إضافة مستخدم أو مسؤول","Ajouter un utilisateur ou administrateur","Add a user or administrator")}</h3>
      <label style={{display:"grid",gap:5,fontSize:13}}>{tr("البريد الإلكتروني لحساب NOVA موثق","E-mail du compte NOVA vérifié","Verified NOVA account email")}<input type="email" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="user@example.com" style={{padding:10,borderRadius:8,border:"1px solid var(--border)",background:"var(--surface-2)",color:"var(--text)"}}/></label>
      <label style={{display:"grid",gap:5,fontSize:13}}>{tr("الدور داخل هذه الشركة","Rôle dans cette entreprise","Role in this company")}<select value={role} onChange={e=>setRole(e.target.value)} style={{padding:10,borderRadius:8,border:"1px solid var(--border)",background:"var(--surface-2)",color:"var(--text)"}}>
        {(fullAdmin ? ROLE_OPTIONS : ROLE_OPTIONS.filter(x=>["procurement_user","requester","viewer"].includes(x))).map(x=><option key={x} value={x}>{label(x)}</option>)}
      </select></label>
      <button type="submit" disabled={busy||!email.trim()} className="nova-company-primary"><UserPlus size={16}/>{tr("إضافة إلى الشركة","Ajouter à l’entreprise","Add to company")}</button>
      <small style={{color:"var(--muted)"}}>{tr("يجب أن يكون المستخدم قد أنشأ حساب NOVA وتحقق من بريده الإلكتروني أولاً.","L’utilisateur doit déjà avoir un compte NOVA et avoir vérifié son adresse e-mail.","The user must already have a NOVA account and a verified email address.")}</small>
    </form>
    {error&&<p role="alert" style={{color:"var(--danger)",fontSize:13}}>{error}</p>}
    {notice&&<p role="status" style={{color:"var(--success)",fontSize:13}}>{notice}</p>}
    <div style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:8}}><h3 style={{margin:0,fontSize:16}}>{tr("أعضاء الشركة","Membres de l’entreprise","Company members")}</h3><button type="button" className="nova-menu-action" disabled={busy} onClick={()=>refresh().catch(e=>setError(e.message))}><RefreshCw size={15}/>{tr("تحديث","Actualiser","Refresh")}</button></div>
    <div style={{display:"grid",gap:9}}>
      {members.map(member=><article key={member.id} style={{display:"grid",gap:9,padding:13,border:"1px solid var(--border)",borderRadius:10,background:"var(--surface)"}}>
        <div style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:10,flexWrap:"wrap"}}>
          <div style={{display:"grid",gap:3,minWidth:0}}><strong>{member.full_name||member.email}</strong><span style={{fontSize:12,color:"var(--muted)"}}>{member.email}</span><span style={{fontSize:12,color:member.is_active?"var(--success)":"var(--danger)"}}>{member.is_active?tr("نشط","Actif","Active"):tr("غير نشط","Inactif","Inactive")}</span></div>
          <Shield size={18} color="var(--muted)"/>
        </div>
        <div style={{display:"flex",gap:8,alignItems:"center",flexWrap:"wrap"}}>
          <select aria-label={tr("دور العضو","Rôle du membre","Member role")} value={member.role} disabled={busy||member.user_id===undefined||(!fullAdmin&&["company_admin","company_admin_limited"].includes(member.role))} onChange={e=>changeRole(member,e.target.value)} style={{flex:"1 1 220px",padding:9,borderRadius:8,border:"1px solid var(--border)",background:"var(--surface-2)",color:"var(--text)"}}>
            {[member.role,...(fullAdmin?ROLE_OPTIONS:ROLE_OPTIONS.filter(x=>["procurement_user","requester","viewer"].includes(x)))].filter((x,i,a)=>a.indexOf(x)===i).map(x=><option key={x} value={x}>{label(x)}</option>)}
          </select>
          {member.is_active && member.user_id!==undefined && <button type="button" disabled={busy||member.role==="company_admin"||member.user_id===undefined} className="nova-menu-action" onClick={()=>remove(member)}><UserX size={15}/>{tr("تعطيل الوصول","Désactiver l’accès","Deactivate access")}</button>}
        </div>
        {canManageAwards && member.is_active && member.role === "procurement_user" && member.user_id !== currentUserId && (
          <label style={{display:"flex",gap:8,alignItems:"center",fontSize:12,paddingTop:7,borderTop:"1px solid var(--border)"}}>
            <input type="checkbox" checked={Boolean(member.can_approve_awards)} disabled={busy} onChange={e=>changeAwardPermission(member,e.target.checked)}/>
            {tr("السماح باعتماد قرارات الترسية", "Autoriser l’approbation des attributions", "Allow award decision approval")}
          </label>
        )}
      </article>)}
      {!members.length&&<p style={{color:"var(--muted)",fontSize:13}}>{tr("لا يوجد أعضاء لعرضهم.","Aucun membre à afficher.","No members to display.")}</p>}
    </div>
    </>}
  {canManageAwards && permissionAudit.length > 0 && (
    <section style={{display:"grid",gap:8,padding:14,border:"1px solid var(--border)",borderRadius:10,background:"var(--surface)"}}>
      <h3 style={{margin:0,fontSize:15}}>{tr("سجل تغييرات الصلاحيات","Historique des autorisations","Permission change audit")}</h3>
      {permissionAudit.map(row=><div key={row.id} style={{display:"grid",gap:3,padding:"8px 0",borderBottom:"1px solid var(--border)",fontSize:12}}>
        <strong>{row.action}</strong>
        <span>{tr("العضوية","Membre","Membership")}: {row.membership_id} · {tr("المنفذ","Acteur","Actor")}: {row.actor_id}</span>
        <span style={{color:"var(--muted)"}}>{row.created_at ? new Date(row.created_at).toLocaleString() : "—"}</span>
      </div>)}
    </section>
  )}
  </section>;
}
