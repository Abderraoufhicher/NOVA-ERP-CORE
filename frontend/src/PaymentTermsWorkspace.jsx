import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useEffect, useMemo, useState } from "react";
import { Plus, Pencil, Trash2, X, Save, ArrowUpDown, LoaderCircle } from "lucide-react";
import { createCompanyPaymentTerm, updateCompanyPaymentTerm, deleteCompanyPaymentTerm } from "./services/api";
import { loadSharedPaymentTerms } from "./services/sharedSettings";

export const paymentTermsStorageKey = (companyId) => `nova-payment-terms-v1-${companyId || "default"}`;

export function readPaymentTerms(companyId) {
  try {
    const value = JSON.parse(localStorage.getItem(paymentTermsStorageKey(companyId)) || "[]");
    return Array.isArray(value) ? value : [];
  } catch { return []; }
}

export default function PaymentTermsWorkspace({ company, language="ar", variant="terms" }) {
  const ar=language==="ar", fr=language==="fr";
  const rtl=["ar", "fa", "ur", "ps", "he"].includes(language);
  const key=paymentTermsStorageKey(company?.id);
  const [rows,setRows]=useState([]);
  const [loading,setLoading]=useState(true);
  const [editing,setEditing]=useState("");
  const [name,setName]=useState("");
  const [code,setCode]=useState("");
  const [description,setDescription]=useState("");
  const [error,setError]=useState("");
  const [sort,setSort]=useState("name");
  const [direction,setDirection]=useState("asc");
  const title=NOVA_MODULE_TITLES[language]?.paymentTerms || (ar?(variant==="term"?"شرط الدفع":"شروط الدفع"):fr?(variant==="term"?"Condition de paiement":"Conditions de paiement"):(variant==="term"?"Payment Term":"Payment Terms"));
  const labels=ar?{name:"اسم الشرط",code:"الرمز",description:"الوصف",add:"إضافة شرط",save:"حفظ",cancel:"إلغاء",edit:"تعديل",remove:"حذف",empty:"لا توجد شروط دفع بعد",loading:"جارٍ تحميل شروط الدفع...",required:"أدخل اسم الشرط أو رمزه.",confirm:"هل تريد حذف شرط الدفع؟"}:fr?{name:"Nom",code:"Code",description:"Description",add:"Ajouter",save:"Enregistrer",cancel:"Annuler",edit:"Modifier",remove:"Supprimer",empty:"Aucune condition de paiement.",loading:"Chargement...",required:"Saisissez un nom ou un code.",confirm:"Supprimer cette condition ?"}:{name:"Name",code:"Code",description:"Description",add:"Add payment term",save:"Save",cancel:"Cancel",edit:"Edit",remove:"Delete",empty:"No payment terms yet.",loading:"Loading payment terms...",required:"Enter a name or code.",confirm:"Delete this payment term?"};
  Object.assign(labels, NOVA_COMMON_TRANSLATIONS[language] || {});

  async function load(){
    if (!company?.id) { setRows([]); setLoading(false); return; }
    setLoading(true);
    try { setRows(await loadSharedPaymentTerms(company.id)); setError(""); }
    catch (err) { setError(err?.message || (ar ? "تعذر تحميل شروط الدفع من الخادم." : "Could not load payment terms from the server.")); }
    finally { setLoading(false); }
  }
  useEffect(()=>{
    load();
    const refresh=()=>load();
    window.addEventListener("storage",refresh);
    window.addEventListener("nova:payment-terms-updated",refresh);
    window.addEventListener("focus",refresh);
    return()=>{
      window.removeEventListener("storage",refresh);
      window.removeEventListener("nova:payment-terms-updated",refresh);
      window.removeEventListener("focus",refresh);
    };
  },[key]);
  const sorted=useMemo(()=>[...rows].sort((a,b)=>String(a[sort]||"").localeCompare(String(b[sort]||""),undefined,{numeric:true,sensitivity:"base"})*(direction==="asc"?1:-1)),[rows,sort,direction]);
  function reset(){setEditing("");setName("");setCode("");setDescription("");setError("");}
  async function save(event){
    event.preventDefault();
    if(!name.trim()&&!code.trim()){setError(labels.required);return;}
    if(!company?.id){setError(ar?"اختر الشركة أولاً.":"Select a company first.");return;}
    const payload={name:name.trim()||code.trim(),code:code.trim()||null,description:description.trim()||null};
    try{
      if(editing && editing!=="new") await updateCompanyPaymentTerm(company.id,editing,payload);
      else await createCompanyPaymentTerm(company.id,payload);
      setRows(await loadSharedPaymentTerms(company.id));
      window.dispatchEvent(new CustomEvent("nova:payment-terms-updated",{detail:{companyId:company.id}}));
      reset();
    }catch(err){setError(err?.message||(ar?"تعذر حفظ شروط الدفع على الخادم.":"Could not save payment terms to the server."));}
  }
  function edit(row){setEditing(row.id);setName(row.name||"");setCode(row.code||"");setDescription(row.description||"");setError("");}
  async function remove(id){
    if(!window.confirm(labels.confirm)||!company?.id)return;
    try{
      await deleteCompanyPaymentTerm(company.id,id);
      setRows(await loadSharedPaymentTerms(company.id));
      window.dispatchEvent(new CustomEvent("nova:payment-terms-updated",{detail:{companyId:company.id}}));
      if(editing===id)reset();
    }catch(err){setError(err?.message||(ar?"تعذر حذف شرط الدفع من الخادم.":"Could not delete payment term from the server."));}
  }
  function toggleSort(field){if(sort===field)setDirection(x=>x==="asc"?"desc":"asc");else{setSort(field);setDirection("asc");}}
  return <section className="nova-payment-terms" dir={rtl?"rtl":"ltr"}>
    <header className="npt-head"><div><h2>{title}</h2><p>{ar?"إدارة قائمة موحدة مرتبطة بنموذج أوامر الشراء.":fr?"Gérer une liste partagée avec le formulaire des bons de commande.":"Manage the shared list used by the purchase order form."}</p></div><button type="button" onClick={()=>{reset();setEditing("new");}} className="npt-primary"><Plus size={15}/>{labels.add}</button></header>
    {error&&<p className="npt-error" role="alert">{error}</p>}
    {editing!==""&&<form className="npt-form" onSubmit={save}>
      <label>{labels.name}<input value={name} onChange={e=>setName(e.target.value)} maxLength={120} placeholder={ar?"مثال: 30 يوم":"e.g. Net 30"}/></label>
      <label>{labels.code}<input value={code} onChange={e=>setCode(e.target.value)} maxLength={40}/></label>
      <label className="wide">{labels.description}<textarea value={description} onChange={e=>setDescription(e.target.value)} maxLength={1000} placeholder={ar?"مثال: 50% مقدم والباقي خلال 30 يوماً":"e.g. 50% advance, balance within 30 days"}/></label>
      <div className="npt-actions"><button type="button" onClick={reset}><X size={14}/>{labels.cancel}</button><button type="submit" className="npt-primary"><Save size={14}/>{labels.save}</button></div>
    </form>}
    {loading?<div className="npt-empty"><LoaderCircle className="npt-spin"/>{labels.loading}</div>:!sorted.length?<div className="npt-empty">{labels.empty}</div>:<div className="npt-table-wrap"><table><thead><tr><th><button onClick={()=>toggleSort("name")}>{labels.name}<ArrowUpDown size={12}/></button></th><th><button onClick={()=>toggleSort("code")}>{labels.code}<ArrowUpDown size={12}/></button></th><th>{labels.description}</th><th>{labels.edit}</th></tr></thead><tbody>{sorted.map(row=><tr key={row.id}><td><strong>{row.name}</strong></td><td><span className="npt-badge">{row.code||"—"}</span></td><td>{row.description||"—"}</td><td><div className="npt-actions"><button onClick={()=>edit(row)}><Pencil size={13}/>{labels.edit}</button><button className="danger" onClick={()=>remove(row.id)}><Trash2 size={13}/>{labels.remove}</button></div></td></tr>)}</tbody></table></div>}
    <style>{".nova-payment-terms{color:var(--text-primary,inherit);font-size:12px}.npt-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}.npt-head h2{margin:0 0 5px;font-size:18px}.npt-head p{margin:0;opacity:.7}.nova-payment-terms button{display:inline-flex;align-items:center;gap:5px;padding:7px 10px;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:5px;background:var(--card-bg,transparent);color:inherit;font:inherit;cursor:pointer}.nova-payment-terms .npt-primary{background:var(--accent,#3B82F6);border-color:var(--accent,#3B82F6);color:white}.npt-form{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:14px 0;padding:14px;border:1px solid var(--border-color,rgba(130,130,150,.2));border-radius:8px}.npt-form label{display:flex;flex-direction:column;gap:5px;font-weight:650}.npt-form input,.npt-form textarea{width:100%;min-height:36px;padding:7px 9px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:5px;background:var(--input-bg,transparent);color:inherit;font:inherit}.npt-form .wide{grid-column:1/-1}.npt-actions{display:flex;gap:7px;flex-wrap:wrap}.npt-form .npt-actions{grid-column:1/-1;justify-content:flex-end}.npt-table-wrap{overflow:auto;margin-top:14px;border:1px solid var(--border-color,rgba(130,130,150,.2));border-radius:7px}.nova-payment-terms table{width:100%;min-width:540px;border-collapse:collapse}.nova-payment-terms th,.nova-payment-terms td{padding:10px;border-bottom:1px solid var(--border-color,rgba(130,130,150,.15));text-align:start}.nova-payment-terms th{background:var(--surface-2,#f3f4f6)}.nova-payment-terms th button{border:0;background:transparent;font-weight:750}.npt-badge{display:inline-flex;padding:4px 8px;border-radius:12px;background:color-mix(in srgb,var(--success,#059669) 12%,var(--surface,white));color:var(--success,#059669)}.npt-empty{padding:28px;text-align:center;opacity:.7}.npt-error{color:var(--danger,#c65d6a)}.npt-actions .danger{color:var(--danger,#d65b5b)}.npt-spin{animation:npt-spin .8s linear infinite}@keyframes npt-spin{to{transform:rotate(360deg)}}@media(max-width:700px){.npt-form{grid-template-columns:1fr}.npt-form .wide{grid-column:auto}}"}</style>
  </section>;
}
