import { useEffect, useState } from "react";
import { ShieldCheck, UserPlus, RefreshCw, UserX, Shield, Mail, Ban } from "lucide-react";
import { getCompanyMembers, addCompanyMember, updateMemberRole, deactivateMember, resendMemberInvite, revokeMemberInvite } from "./services/api";

const ROLE_OPTIONS = ["company_admin_limited","procurement_manager","procurement_user","requester","viewer","accounts_manager","accounts_clerk","hr_manager"];

export default function CompanyAdministration({ company, language = "en", userRole = "viewer" }) {
  const ar = language === "ar", fr = language === "fr";
  const tr = (a,f,e) => ar ? a : fr ? f : e;
  const fullAdmin = userRole === "company_admin";
  const [members,setMembers] = useState([]);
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
  // Invite lifecycle: pending invites grant no company access until accepted.
  // "expired" is derived client-side from invite_expires_at (backend stores
  // pending/accepted/declined/revoked only).
  const inviteState = member => {
    const status = member.invite_status || "accepted";
    if (status === "pending" && member.invite_expires_at && new Date(member.invite_expires_at) < new Date()) return "expired";
    return status;
  };
  const inviteLabel = state => ({
    pending: tr("دعوة معلّقة — بانتظار القبول","Invitation en attente d’acceptation","Invitation pending acceptance"),
    expired: tr("دعوة منتهية","Invitation expirée","Invitation expired"),
    declined: tr("دعوة مرفوضة","Invitation refusée","Invitation declined"),
    revoked: tr("دعوة ملغاة","Invitation révoquée","Invitation revoked"),
    accepted: tr("مقبولة","Acceptée","Accepted")
  })[state] || state;
  // Mirror backend guard table: only full admin manages privileged roles;
  // limited admin / procurement manager manage procurement_user/requester/viewer.
  const canManageMember = member => fullAdmin || ["procurement_user","requester","viewer"].includes(member.role);
  const friendlyError = e => {
    const detail = e?.message || "";
    const prefix = {
      401: tr("انتهت جلستك. سجّل الدخول مجددًا.","Votre session a expiré. Reconnectez-vous.","Your session expired. Please sign in again."),
      403: tr("ليست لديك صلاحية لهذا الإجراء.","Vous n’avez pas la permission pour cette action.","You do not have permission for this action."),
      409: tr("تعارض مع الحالة الحالية للعضوية أو الدعوة.","Conflit avec l’état actuel du membre ou de l’invitation.","This conflicts with the current membership or invitation state."),
      422: tr("بيانات غير صالحة. تحقق من البريد والدور.","Données invalides. Vérifiez l’e-mail et le rôle.","Invalid data. Check the email and role.")
    }[e?.status];
    return prefix ? (detail && detail !== prefix ? `${prefix} (${detail})` : prefix) : (detail || tr("حدث خطأ غير متوقع.","Une erreur inattendue s’est produite.","An unexpected error occurred."));
  };
  const refresh = async () => setMembers(await getCompanyMembers(company.id));
  useEffect(() => { setMembers([]); if(company?.id) refresh().catch(e=>setError(friendlyError(e))); }, [company?.id]);
  const submit = async e => {
    e.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      const result = await addCompanyMember(company.id,{email,role});
      setEmail(""); setRole("requester"); await refresh();
      // Honest copy: invite is pending until accepted; never claim the
      // member was added or the email sent when delivery failed.
      if (result?.invitation_sent) {
        setNotice(tr("أُرسلت الدعوة. لن يحصل المستخدم على أي وصول حتى يقبلها.","Invitation envoyée. L’utilisateur n’aura aucun accès avant de l’accepter.","Invitation sent. The user has no access until they accept it."));
      } else {
        setError(tr("أُنشئت الدعوة لكن لم يُرسل البريد. أعد إرسالها من قائمة الأعضاء بعد ضبط البريد.","Invitation créée mais l’e-mail n’a pas été envoyé. Renvoyez-la depuis la liste des membres.","Invitation created but the email was not sent. Resend it from the member list once email is configured."));
      }
    } catch(e) { setError(friendlyError(e)); } finally { setBusy(false); }
  };
  const changeRole = async (member,next) => {
    if(next===member.role) return;
    setBusy(true); setError(""); setNotice("");
    try { await updateMemberRole(company.id,member.id,next); await refresh(); }
    catch(e) { setError(friendlyError(e)); } finally { setBusy(false); }
  };
  const remove = async member => {
    if(!window.confirm(tr("هل تريد تعطيل وصول هذا المستخدم إلى الشركة؟","Désactiver l’accès de cet utilisateur à l’entreprise ?","Deactivate this user's access to the company?"))) return;
    setBusy(true); setError(""); setNotice("");
    try { await deactivateMember(company.id,member.id); await refresh(); }
    catch(e) { setError(friendlyError(e)); } finally { setBusy(false); }
  };
  const resend = async member => {
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await resendMemberInvite(company.id,member.id);
      await refresh();
      if (result?.invitation_sent) setNotice(tr("أُعيد إرسال الدعوة. الرابط السابق لم يعد صالحًا.","Invitation renvoyée. L’ancien lien n’est plus valide.","Invitation resent. The previous link is no longer valid."));
      else setError(tr("جُدّد رمز الدعوة لكن لم يُرسل البريد. تحقق من إعدادات البريد ثم أعد الإرسال.","Jeton renouvelé mais l’e-mail n’a pas été envoyé. Vérifiez la configuration e-mail puis renvoyez.","Invite token rotated but the email was not sent. Check email configuration, then resend."));
    } catch(e) { setError(friendlyError(e)); } finally { setBusy(false); }
  };
  const revoke = async member => {
    if(!window.confirm(tr("هل تريد إلغاء هذه الدعوة المعلّقة؟","Révoquer cette invitation en attente ?","Revoke this pending invitation?"))) return;
    setBusy(true); setError(""); setNotice("");
    try { await revokeMemberInvite(company.id,member.id); await refresh(); setNotice(tr("أُلغيت الدعوة.","Invitation révoquée.","Invitation revoked.")); }
    catch(e) { setError(friendlyError(e)); } finally { setBusy(false); }
  };
  return <section style={{display:"grid",gap:16,color:"var(--text)"}}>
    <header style={{display:"flex",alignItems:"center",gap:10}}>
      <ShieldCheck size={24}/><div><h2 style={{margin:0,fontSize:20}}>{tr("إدارة الشركة","Administration de l’entreprise","Company Administration")}</h2><p style={{margin:"4px 0 0",color:"var(--muted)",fontSize:13}}>{company.name}</p></div>
    </header>
    <div style={{padding:14,border:"1px solid var(--border)",borderRadius:12,background:"var(--surface-2)",fontSize:13,lineHeight:1.7}}>
      <strong>{tr("إدارة المسؤولين والصلاحيات","Gestion des administrateurs et des autorisations","Administrators & permissions")}</strong><br/>
      {tr("يمكن لمالك الشركة إضافة مسؤولين محدودي الصلاحيات. لا يمكنهم منح ملكية الشركة أو إدارة صلاحيات المسؤولين الآخرين أو الوصول إلى شركات أخرى.","Le propriétaire peut ajouter des administrateurs aux droits limités. Ils ne peuvent pas attribuer la propriété ni gérer les autres administrateurs ou accéder à d’autres entreprises.","The company owner can add limited administrators. They cannot grant company ownership, manage other administrators, or access other companies.")}
    </div>
    <form onSubmit={submit} style={{display:"grid",gap:10,padding:16,border:"1px solid var(--border)",borderRadius:12,background:"var(--surface)"}}>
      <h3 style={{margin:0,fontSize:16}}><UserPlus size={17} style={{verticalAlign:"middle",marginInlineEnd:7}}/>{tr("دعوة مستخدم أو مسؤول","Inviter un utilisateur ou administrateur","Invite a user or administrator")}</h3>
      <label style={{display:"grid",gap:5,fontSize:13}}>{tr("البريد الإلكتروني لحساب NOVA موثق","E-mail du compte NOVA vérifié","Verified NOVA account email")}<input type="email" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="user@example.com" style={{padding:10,borderRadius:8,border:"1px solid var(--border)",background:"var(--surface-2)",color:"var(--text)"}}/></label>
      <label style={{display:"grid",gap:5,fontSize:13}}>{tr("الدور داخل هذه الشركة","Rôle dans cette entreprise","Role in this company")}<select value={role} onChange={e=>setRole(e.target.value)} style={{padding:10,borderRadius:8,border:"1px solid var(--border)",background:"var(--surface-2)",color:"var(--text)"}}>
        {(fullAdmin ? ROLE_OPTIONS : ROLE_OPTIONS.filter(x=>["procurement_user","requester","viewer"].includes(x))).map(x=><option key={x} value={x}>{label(x)}</option>)}
      </select></label>
      <button type="submit" disabled={busy||!email.trim()} className="nova-company-primary"><UserPlus size={16}/>{tr("إرسال الدعوة","Envoyer l’invitation","Send invitation")}</button>
      <small style={{color:"var(--muted)"}}>{tr("يجب أن يكون لدى المستخدم حساب NOVA موثق. لن يحصل على أي وصول حتى يقبل الدعوة.","L’utilisateur doit avoir un compte NOVA vérifié. Aucun accès avant acceptation de l’invitation.","The user must have a verified NOVA account. They get no access until they accept the invitation.")}</small>
    </form>
    {error&&<p role="alert" style={{color:"var(--danger)",fontSize:13}}>{error}</p>}
    {notice&&<p role="status" style={{color:"var(--success)",fontSize:13}}>{notice}</p>}
    <div style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:8}}><h3 style={{margin:0,fontSize:16}}>{tr("أعضاء الشركة","Membres de l’entreprise","Company members")}</h3><button type="button" className="nova-menu-action" disabled={busy} onClick={()=>refresh().catch(e=>setError(friendlyError(e)))}><RefreshCw size={15}/>{tr("تحديث","Actualiser","Refresh")}</button></div>
    <div style={{display:"grid",gap:9}}>
      {members.map(member=><article key={member.id} style={{display:"grid",gap:9,padding:13,border:"1px solid var(--border)",borderRadius:10,background:"var(--surface)"}}>
        <div style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:10,flexWrap:"wrap"}}>
          <div style={{display:"grid",gap:3,minWidth:0}}><strong>{member.full_name||member.email}</strong><span style={{fontSize:12,color:"var(--muted)"}}>{member.email}</span>{inviteState(member)==="accepted"
            ? <span style={{fontSize:12,color:member.is_active?"var(--success)":"var(--danger)"}}>{member.is_active?tr("نشط","Actif","Active"):tr("غير نشط","Inactif","Inactive")}</span>
            : <span style={{fontSize:12,color:"var(--warning, #b45309)"}}>{inviteLabel(inviteState(member))}{member.invite_expires_at && inviteState(member)!=="revoked" && inviteState(member)!=="declined" ? ` · ${tr("تنتهي","expire le","expires")} ${new Date(member.invite_expires_at).toLocaleDateString()}` : ""}</span>}
          </div>
          <Shield size={18} color="var(--muted)"/>
        </div>
        {inviteState(member)==="accepted" ? <div style={{display:"flex",gap:8,alignItems:"center",flexWrap:"wrap"}}>
          <select aria-label={tr("دور العضو","Rôle du membre","Member role")} value={member.role} disabled={busy||member.user_id===undefined||!canManageMember(member)} onChange={e=>changeRole(member,e.target.value)} style={{flex:"1 1 220px",padding:9,borderRadius:8,border:"1px solid var(--border)",background:"var(--surface-2)",color:"var(--text)"}}>
            {[member.role,...(fullAdmin?ROLE_OPTIONS:ROLE_OPTIONS.filter(x=>["procurement_user","requester","viewer"].includes(x)))].filter((x,i,a)=>a.indexOf(x)===i).map(x=><option key={x} value={x}>{label(x)}</option>)}
          </select>
          {member.is_active && member.user_id!==undefined && canManageMember(member) && <button type="button" disabled={busy||member.role==="company_admin"} className="nova-menu-action" onClick={()=>remove(member)}><UserX size={15}/>{tr("تعطيل الوصول","Désactiver l’accès","Deactivate access")}</button>}
        </div> : <div style={{display:"flex",gap:8,alignItems:"center",flexWrap:"wrap"}}>
          <span style={{fontSize:12,color:"var(--muted)",flex:"1 1 220px"}}>{label(member.role)} · {tr("لا وصول قبل قبول الدعوة؛ تغيير الدور يتطلب إلغاء الدعوة وإعادة إرسالها.","Aucun accès avant acceptation ; pour changer le rôle, révoquez puis réinvitez.","No access before acceptance; to change the role, revoke and re-invite.")}</span>
          {(inviteState(member)==="pending"||inviteState(member)==="expired") && canManageMember(member) && <>
            <button type="button" disabled={busy} className="nova-menu-action" onClick={()=>resend(member)}><Mail size={15}/>{tr("إعادة إرسال الدعوة","Renvoyer l’invitation","Resend invitation")}</button>
            <button type="button" disabled={busy} className="nova-menu-action" onClick={()=>revoke(member)}><Ban size={15}/>{tr("إلغاء الدعوة","Révoquer l’invitation","Revoke invitation")}</button>
          </>}
        </div>}
      </article>)}
      {!members.length&&<p style={{color:"var(--muted)",fontSize:13}}>{tr("لا يوجد أعضاء لعرضهم.","Aucun membre à afficher.","No members to display.")}</p>}
    </div>
  </section>;
}
