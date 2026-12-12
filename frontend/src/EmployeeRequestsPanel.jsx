import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useEffect, useState } from "react";
import { getToken } from "./services/api";

const API = (import.meta.env.VITE_API_BASE_URL || "https://nova-api-xpv0.onrender.com").replace(/\/+$/, "");

async function call(companyId, path, options = {}) {
  const response = await fetch(`${API}/procurement/companies/${encodeURIComponent(companyId)}/hr${path}`, {
    ...options,
    headers: { Accept: "application/json", ...(options.body ? { "Content-Type": "application/json" } : {}), ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}), ...(options.headers || {}) },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "تعذر تنفيذ العملية");
  return data;
}

export default function EmployeeRequestsPanel({ company, language = "ar" }) {
  const ar = language === "ar";
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const [rows, setRows] = useState([]);
  const [profiles, setProfiles] = useState([]);
  const [notifications, setNotifications] = useState([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [form, setForm] = useState({ leave_type: "Annual", start_date: "", end_date: "", reason: "" });
  const [profileDrafts, setProfileDrafts] = useState({});

  const t = ar ? {
    title:"طلبات الموظفين", subtitle:"متاحة من جميع أقسام الشركة — الموظف ← المدير المباشر ← الموارد البشرية",
    leave:"طلب إجازة", type:"نوع الإجازة", start:"من تاريخ", end:"إلى تاريخ", days:"عدد الأيام", reason:"السبب", submit:"إرسال الطلب",
    refresh:"تحديث", pending_manager:"بانتظار موافقة المدير المباشر", pending_hr:"بانتظار اعتماد الموارد البشرية", approved:"معتمد نهائياً", rejected:"مرفوض",
    approve:"موافقة", reject:"رفض", note:"ملاحظة القرار (اختياري)", empty:"لا توجد طلبات حالياً", history:"الطلب يمر بمرحلتين إلزاميتين",
    directory:"الهيكل الإداري", department:"القسم", manager:"المدير المباشر", balance:"رصيد الإجازة السنوية", save:"حفظ", employee:"الموظف", noManager:"بدون مدير محدد",
    annual:"سنوية", sick:"مرضية", unpaid:"بدون راتب", emergency:"طارئة",
    computedDays:"عدد الأيام (محسوب تلقائياً)", halfDayNote:"تُحسب الإجازة بأيام كاملة شاملة يومي البداية والنهاية؛ إجازة نصف اليوم غير مدعومة.",
    invalidRange:"تاريخ النهاية لا يمكن أن يسبق تاريخ البداية.", tooLong:"لا يمكن أن تتجاوز الإجازة 365 يوماً."
  } : {
    title:"Employee requests", subtitle:"Available across all departments — Employee → Direct manager → HR",
    leave:"Leave request", type:"Leave type", start:"Start date", end:"End date", days:"Days", reason:"Reason", submit:"Submit request",
    refresh:"Refresh", pending_manager:"Awaiting direct manager", pending_hr:"Awaiting HR final approval", approved:"Finally approved", rejected:"Rejected",
    approve:"Approve", reject:"Reject", note:"Decision note (optional)", empty:"No requests yet", history:"Two mandatory approval stages",
    directory:"Reporting lines", department:"Department", manager:"Direct manager", balance:"Annual leave balance", save:"Save", employee:"Employee", noManager:"No manager assigned",
    annual:"Annual", sick:"Sick", unpaid:"Unpaid", emergency:"Emergency",
    computedDays:"Days (calculated automatically)", halfDayNote:"Leave is counted in whole days including both start and end dates; half-day leave is not supported.",
    invalidRange:"End date cannot be earlier than start date.", tooLong:"Leave request cannot exceed 365 days."
  };
  Object.assign(t, NOVA_COMMON_TRANSLATIONS[language] || {});

  async function load() {
    if (!company?.id) return;
    setLoading(true); setError("");
    try {
      const list = await call(company.id, "/leave-requests");
      setRows(Array.isArray(list) ? list : []);
      try { const inbox = await call(company.id, "/notifications"); setNotifications(Array.isArray(inbox) ? inbox : []); } catch { setNotifications([]); }
      try {
        const staff = await call(company.id, "/employees");
        setProfiles(Array.isArray(staff) ? staff : []);
        setProfileDrafts(Object.fromEntries((staff || []).map(p => [p.membership_id, { department:p.department || "", direct_manager_membership_id:p.direct_manager_membership_id || "", annual_leave_balance:p.annual_leave_balance ?? 0 }])));
      } catch { setProfiles([]); }
    } catch (e) { setError(e.message); }
    finally { setLoading(false); }
  }

  useEffect(() => { load(); }, [company?.id]);

  async function markRead(id) { try { await call(company.id, `/notifications/${id}/read`, { method:"POST" }); setNotifications(items=>items.map(item=>item.id===id?{...item,read:true}:item)); } catch(e) { setError(e.message); } }

  // Server computes inclusive whole days ((end - start) + 1) and ignores any
  // client-supplied days; mirror that here for display only. Half-day leave
  // is not supported.
  const computedDays = (() => {
    if (!form.start_date || !form.end_date) return null;
    const start = Date.parse(`${form.start_date}T00:00:00Z`);
    const end = Date.parse(`${form.end_date}T00:00:00Z`);
    if (Number.isNaN(start) || Number.isNaN(end)) return null;
    return Math.round((end - start) / 86400000) + 1;
  })();
  const rangeInvalid = computedDays !== null && computedDays < 1;
  const rangeTooLong = computedDays !== null && computedDays > 365;

  async function submit(e) {
    e.preventDefault(); setError(""); setNotice("");
    if (rangeInvalid) { setError(t.invalidRange); return; }
    if (rangeTooLong) { setError(t.tooLong); return; }
    setBusy("submit");
    try {
      await call(company.id, "/leave-requests", { method:"POST", body:JSON.stringify({ leave_type:form.leave_type, start_date:form.start_date, end_date:form.end_date, reason:form.reason }) });
      setNotice(ar ? "تم إرسال الطلب إلى المدير المباشر." : "Request sent to the direct manager.");
      setForm({ leave_type:"Annual", start_date:"", end_date:"", reason:"" });
      await load();
    } catch(e) { setError(e.message); }
    finally { setBusy(""); }
  }

  async function decide(row, stage, decision) {
    const note = window.prompt(t.note) || "";
    setBusy(row.id); setError(""); setNotice("");
    try {
      await call(company.id, `/leave-requests/${row.id}/${stage}-decision`, { method:"POST", body:JSON.stringify({ decision, note }) });
      setNotice(ar ? "تم تسجيل القرار وتحديث حالة الطلب." : "Decision saved and request status updated.");
      await load();
    } catch(e) { setError(e.message); }
    finally { setBusy(""); }
  }

  async function saveProfile(id) {
    setBusy(id); setError(""); setNotice("");
    try {
      const p = profileDrafts[id] || {};
      await call(company.id, `/employees/${id}`, { method:"PUT", body:JSON.stringify({ department:p.department || null, direct_manager_membership_id:p.direct_manager_membership_id || null, annual_leave_balance:Number(p.annual_leave_balance ?? 0) }) });
      setNotice(ar ? "تم حفظ الهيكل الإداري." : "Reporting line saved.");
      await load();
    } catch(e) { setError(e.message); }
    finally { setBusy(""); }
  }

  const inputStyle = { width:"100%", minWidth:0, minHeight:40, padding:"9px 11px", border:"1px solid var(--border, #ddd)", borderRadius:9, background:"var(--surface, transparent)", color:"inherit", font:"inherit", fontSize:13 };
  const btn = { border:0, borderRadius:8, padding:"9px 13px", font:"inherit", fontSize:12, fontWeight:700, cursor:"pointer" };

  return <section style={{ marginBottom:18, padding:16, border:"1px solid var(--border, rgba(130,130,150,.22))", borderRadius:14, background:"var(--surface, transparent)", display:"grid", gap:14 }} dir={rtl ? "rtl" : "ltr"}>
    <header style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:12,flexWrap:"wrap"}}>
      <div><h3 style={{margin:"0 0 5px",fontSize:16}}>{(NOVA_MODULE_TITLES[language]?.employeeRequests || t.title)}</h3><p style={{margin:0,fontSize:12,color:"var(--muted,#888)"}}>{t.subtitle}</p></div>
      <button type="button" onClick={load} disabled={loading} style={{...btn,background:"var(--surface-2,rgba(120,120,140,.08))",color:"inherit"}}>{t.refresh}</button>
    </header>
    {error && <p role="alert" style={{margin:0,color:"var(--danger,#c44)",fontSize:12}}>{error}</p>}
    {notice && <p role="status" style={{margin:0,color:"var(--success,#19875b)",fontSize:12}}>{notice}</p>}
    {notifications.length > 0 && <div style={{display:"grid",gap:6}}><strong style={{fontSize:12}}>{ar?"الإشعارات":"Notifications"}</strong>{notifications.map(n=><button type="button" key={n.id} onClick={()=>markRead(n.id)} style={{textAlign:"start",border:"1px solid var(--border,rgba(130,130,150,.2))",borderRadius:8,padding:9,background:n.read?"transparent":"var(--accent-soft,rgba(103,82,213,.08))",color:"inherit",font:"inherit",fontSize:12,opacity:n.read ? 0.7 : 1}}>{n.message} · {new Date(n.created_at).toLocaleString()}</button>)}</div>}
    <form onSubmit={submit} style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(145px,1fr))",gap:9,alignItems:"end"}}>
      <label style={{display:"grid",gap:5,fontSize:12}}>{t.type}<select style={inputStyle} value={form.leave_type} onChange={e=>setForm({...form,leave_type:e.target.value})}><option value="Annual">{t.annual}</option><option value="Sick">{t.sick}</option><option value="Unpaid">{t.unpaid}</option><option value="Emergency">{t.emergency}</option></select></label>
      <label style={{display:"grid",gap:5,fontSize:12}}>{t.start}<input required type="date" style={inputStyle} value={form.start_date} onChange={e=>setForm({...form,start_date:e.target.value})}/></label>
      <label style={{display:"grid",gap:5,fontSize:12}}>{t.end}<input required type="date" min={form.start_date || undefined} style={inputStyle} value={form.end_date} onChange={e=>setForm({...form,end_date:e.target.value})}/></label>
      <div style={{display:"grid",gap:5,fontSize:12}}><span>{t.computedDays}</span><output aria-live="polite" style={{...inputStyle,display:"flex",alignItems:"center",fontWeight:700,color:rangeInvalid||rangeTooLong?"var(--danger,#c44)":"inherit"}}>{computedDays === null ? "—" : rangeInvalid ? t.invalidRange : `${computedDays} ${t.days}`}</output><span style={{color:"var(--muted,#888)"}}>{t.halfDayNote}</span></div>
      <label style={{display:"grid",gap:5,fontSize:12,gridColumn:"span 2"}}>{t.reason}<input style={inputStyle} maxLength={2000} value={form.reason} onChange={e=>setForm({...form,reason:e.target.value})}/></label>
      <button disabled={busy==="submit" || rangeInvalid || rangeTooLong} style={{...btn,background:"var(--accent,#7865dc)",color:"#fff",minHeight:40}}>{t.submit}</button>
    </form>
    <div style={{display:"grid",gap:9}}>
      {rows.length === 0 ? <p style={{margin:0,fontSize:12,color:"var(--muted,#888)"}}>{loading ? "…" : t.empty}</p> : rows.map(row => <article key={row.id} style={{border:"1px solid var(--border,rgba(130,130,150,.2))",borderRadius:10,padding:12,display:"grid",gap:8}}>
        <div style={{display:"flex",justifyContent:"space-between",gap:10,flexWrap:"wrap"}}><strong style={{fontSize:13}}>{row.requester_name || t.employee} · {row.leave_type} · {row.days} {t.days}</strong><span style={{fontSize:11,fontWeight:700,color:row.status==="rejected"?"var(--danger,#c44)":row.status==="approved"?"var(--success,#19875b)":"var(--accent,#7865dc)"}}>{t[row.status] || row.status}</span></div>
        <div style={{fontSize:12,color:"var(--muted,#888)"}}>{row.start_date} — {row.end_date} · {row.manager_name || t.noManager} {row.reason ? "· "+row.reason : ""}</div>
        {row.manager_note && <div style={{fontSize:12}}>{ar?"ملاحظة المدير: ":"Manager note: "}{row.manager_note}</div>}
        {row.hr_note && <div style={{fontSize:12}}>{ar?"ملاحظة الموارد البشرية: ":"HR note: "}{row.hr_note}</div>}
        <div style={{display:"flex",gap:8,flexWrap:"wrap"}}>
          {row.status==="pending_manager" && <><button disabled={!!busy} onClick={()=>decide(row,"manager","approve")} style={{...btn,background:"var(--success,#19875b)",color:"#fff"}}>{t.approve}</button><button disabled={!!busy} onClick={()=>decide(row,"manager","reject")} style={{...btn,background:"var(--surface-2,rgba(120,120,140,.08))",color:"var(--danger,#c44)"}}>{t.reject}</button></>}
          {row.status==="pending_hr" && <><button disabled={!!busy} onClick={()=>decide(row,"hr","approve")} style={{...btn,background:"var(--success,#19875b)",color:"#fff"}}>{t.approve}</button><button disabled={!!busy} onClick={()=>decide(row,"hr","reject")} style={{...btn,background:"var(--surface-2,rgba(120,120,140,.08))",color:"var(--danger,#c44)"}}>{t.reject}</button></>}
        </div>
      </article>)}
    </div>
    {profiles.length > 0 && <details style={{borderTop:"1px solid var(--border,rgba(130,130,150,.2))",paddingTop:12}}><summary style={{cursor:"pointer",fontWeight:750,fontSize:13}}>{t.directory}</summary><div style={{display:"grid",gap:9,marginTop:12}}>{profiles.map(p => <div key={p.membership_id} style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(180px,1fr))",gap:8,alignItems:"center"}}><span style={{fontSize:12,fontWeight:650}}>{p.full_name || p.email}</span><input aria-label={t.department} placeholder={t.department} style={inputStyle} value={profileDrafts[p.membership_id]?.department || ""} onChange={e=>setProfileDrafts({...profileDrafts,[p.membership_id]:{...profileDrafts[p.membership_id],department:e.target.value}})}/><select aria-label={t.manager} style={inputStyle} value={profileDrafts[p.membership_id]?.direct_manager_membership_id || ""} onChange={e=>setProfileDrafts({...profileDrafts,[p.membership_id]:{...profileDrafts[p.membership_id],direct_manager_membership_id:e.target.value}})}><option value="">{t.noManager}</option>{profiles.filter(m=>m.membership_id!==p.membership_id).map(m=><option key={m.membership_id} value={m.membership_id}>{m.full_name || m.email}</option>)}</select><input aria-label={t.balance} title={t.balance} type="number" min="0" max="365" step="0.5" style={inputStyle} value={profileDrafts[p.membership_id]?.annual_leave_balance ?? 0} onChange={e=>setProfileDrafts({...profileDrafts,[p.membership_id]:{...profileDrafts[p.membership_id],annual_leave_balance:e.target.value}})}/><button type="button" disabled={!!busy} onClick={()=>saveProfile(p.membership_id)} style={{...btn,background:"var(--accent,#7865dc)",color:"#fff"}}>{t.save}</button></div>)}</div></details>}
  </section>;
}
