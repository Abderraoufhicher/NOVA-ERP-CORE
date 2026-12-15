import { useMemo, useState } from "react";
import { Sparkles, X, Search } from "lucide-react";

const norm = (value) => String(value ?? "").normalize("NFKC").toLocaleLowerCase().trim();
const monthRange = (offset = 0) => {
  const now = new Date();
  const start = new Date(now.getFullYear(), now.getMonth() + offset, 1);
  const end = new Date(now.getFullYear(), now.getMonth() + offset + 1, 0);
  const day = (date) => date.getFullYear() + "-" + String(date.getMonth()+1).padStart(2,"0") + "-" + String(date.getDate()).padStart(2,"0");
  return [day(start), day(end)];
};

export function matchesSmartFilters(row, filters = {}) {
  if (filters.status) {
    const status = norm(row.status || (row.is_active === false ? "blocked" : "active"));
    if (filters.status === "pending" ? !["pending","submitted"].includes(status) : !status.includes(norm(filters.status))) return false;
  }
  if (filters.supplier) {
    const supplier = norm(row.supplier_name_snapshot || row.supplier_name || row.vendor_name || row.supplier?.name || row.supplier?.company_name || "");
    if (!supplier.includes(norm(filters.supplier))) return false;
  }
  if (filters.project) { const project = norm(row.project_name || row.project_subcontractor || row.project?.name || row.requested_for || ""); if (!project.includes(norm(filters.project))) return false; }
  if (filters.number) { const number = norm(row.po_number || row.request_number || row.purchase_order_number || row.id || ""); if (!number.includes(norm(filters.number))) return false; }
  if (filters.city) {
    const place = norm([row.city,row.address,row.country,row.delivery_location,row.location].filter(Boolean).join(" "));
    if (!place.includes(norm(filters.city))) return false;
  }
  if (filters.minAmount != null) {
    const itemTotal = Array.isArray(row.items) ? row.items.reduce((sum,item)=>sum + (Number(item.quantity)||0) * (Number(item.estimated_unit_price ?? item.unit_price)||0),0) : 0;
    const amount = Number(row.total_amount ?? row.total ?? row.amount ?? row.estimated_total ?? row.total_value ?? itemTotal);
    if (!Number.isFinite(amount) || amount < filters.minAmount) return false;
  }
  const dateValue = row.created_at || row.issued_at || row.requested_date || row.registered_at || row.registration_date;
  if (filters.fromDate || filters.toDate) {
    if (!dateValue) return false;
    const day = new Date(dateValue).toISOString().slice(0,10);
    if (filters.fromDate && day < filters.fromDate) return false;
    if (filters.toDate && day > filters.toDate) return false;
  }
  if (filters.activeOnly && row.is_active === false) return false;
  if (filters.text) { const values = [row.po_number,row.request_number,row.description,row.name,row.supplier_name,row.supplier_name_snapshot,row.vendor_name,row.project_name,row.project_subcontractor,row.status].filter(Boolean).join(" "); if (!norm(values).includes(norm(filters.text))) return false; }
  return true;
}

function parseQuery(query, rows, kind) {
  const q = norm(query);
  const filters = {};
  const statuses = [
    [["معلق","معلّق","معلقة","معلّقة","pending","submitted","قيد الانتظار"],"pending"],
    [["معتمد","موافق","approved"],"approved"],
    [["مسودة","draft"],"draft"],
    [["ملغي","ملغى","cancelled","canceled"],"cancelled"],
    [["صادر","issued"],"issued"],
    [["نشط","active","فعال"],"active"],
    [["موقوف","محظور","blocked","on hold","غير نشط"],"blocked"],
  ];
  for (const [words,value] of statuses) if (words.some(word => q.includes(norm(word)))) { filters.status=value; break; }
  const amount = q.match(/(?:أكثر من|اكبر من|greater than|over|above|more than|at least|>=)\s*([\d,]+(?:\.\d+)?)/i) || q.match(/([\d,]+(?:\.\d+)?)\s*(?:درهم|aed|دولار|usd)/i);
  if (amount) filters.minAmount=Number(amount[1].replace(/,/g,""));
  if (/الشهر الماضي|last month|mois dernier/.test(q)) [filters.fromDate,filters.toDate]=monthRange(-1);
  else if (/هذا الشهر|this month|ce mois/.test(q)) [filters.fromDate,filters.toDate]=monthRange(0);
  const city = ["دبي","dubai","أبوظبي","abu dhabi","الشارقة","sharjah","راس الخيمة","ras al khaimah"];
  const foundCity=city.find(v=>q.includes(norm(v)));
  if(foundCity) filters.city=foundCity;
  if (kind !== "vendors") {
    const candidates = rows.map(row=>row.supplier_name_snapshot||row.supplier_name||row.vendor_name||row.supplier?.name||row.supplier?.company_name).filter(Boolean);
    const match=candidates.sort((a,b)=>String(b).length-String(a).length).find(name=>q.includes(norm(name)));
    if(match) filters.supplier=match;
  }
  if (kind === "vendors" && filters.status === "active") filters.activeOnly=true;
  const projects = rows.map(row=>row.project_name||row.project_subcontractor||row.project?.name||row.requested_for).filter(Boolean);
  const projectMatch = projects.sort((a,b)=>String(b).length-String(a).length).find(value=>q.includes(norm(value)));
  if(projectMatch) filters.project=projectMatch;
  const numbers = rows.map(row=>row.po_number||row.request_number||row.purchase_order_number).filter(Boolean);
  const numberMatch = numbers.find(value=>q.includes(norm(value)));
  if(numberMatch) filters.number=numberMatch;
  if (!Object.keys(filters).length) filters.text=query.trim();
  return filters;
}

export default function AISmartSearch({ rows=[], kind="orders", language="ar", onFiltersChange }) {
  const [query,setQuery]=useState("");
  const [filters,setFilters]=useState({});
  const rtl=language==="ar";
  const t=language==="ar"
    ? {placeholder:"اكتب ما تريد البحث عنه بلغة طبيعية...",hint:"جرّب: ابحث بأمر الشراء، اسم المورد، المشروع، المبلغ، التاريخ، الحالة",apply:"تطبيق البحث الذكي",noMatch:"لم أتعرف على فلاتر محددة؛ استخدم البحث العادي أو أضف اسم المورد/الحالة/المبلغ."}
    : language==="fr"
      ? {placeholder:"Décrivez votre recherche en langage naturel...",hint:"Essayez : commande, fournisseur, projet, montant, date ou statut",apply:"Appliquer",noMatch:"Aucun filtre reconnu. Essayez un fournisseur, un statut ou un montant."}
      : {placeholder:"Describe what you want to find in natural language...",hint:"Try: purchase order, supplier, project, amount, date, status",apply:"Apply smart search",noMatch:"No specific filters detected. Try a supplier, status or amount."};
  const chips=useMemo(()=>Object.entries(filters).filter(([key])=>key!=="text"),[filters]);
  function apply(event){event.preventDefault();const next=parseQuery(query,rows,kind);setFilters(next);onFiltersChange?.(next);}
  function remove(key){const next={...filters};delete next[key];setFilters(next);onFiltersChange?.(next);}
  function clear(){setQuery("");setFilters({});onFiltersChange?.({});}
  return <section className="nova-ai-search" dir={rtl?"rtl":"ltr"}>
    <form className="nova-ai-search-form" onSubmit={apply}>
      <Sparkles size={18}/><input value={query} onChange={e=>setQuery(e.target.value)} placeholder={t.placeholder} aria-label={t.placeholder}/>
      <button type="submit" disabled={!query.trim()}><Search size={15}/>{t.apply}</button>
      {(query||chips.length>0)&&<button type="button" className="nova-ai-clear" onClick={clear}><X size={14}/></button>}
    </form>
    <p className="nova-ai-hint">{t.hint}</p>
    {filters.text && <p className="nova-ai-hint">{t.noMatch}</p>}
    {!!chips.length&&<div className="nova-ai-chips">{chips.map(([key,value])=><button type="button" key={key} onClick={()=>remove(key)}>{({status:rtl?"الحالة":"Status",supplier:rtl?"المورد":"Supplier",project:rtl?"المشروع":"Project",number:rtl?"رقم الأمر":"Order no.",city:rtl?"المدينة":"City",minAmount:rtl?"الحد الأدنى":"Minimum",fromDate:rtl?"من تاريخ":"From",toDate:rtl?"إلى تاريخ":"To",activeOnly:rtl?"النشط فقط":"Active only"})[key]}: {String(value)} <X size={12}/></button>)}</div>}
  </section>;
}
