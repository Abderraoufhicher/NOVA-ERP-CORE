import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowUpRight, ShoppingCart, Bot, Boxes, FileText, Plus, AlertCircle } from "lucide-react";
import { getAgentControl, getAccountsInvoices } from "./services/api";
import { getManualPurchaseOrders } from "./services/manualPurchaseOrders";

const copy = {
  ar: { title:"نظرة عامة", subtitle:"ملخص حي لعمليات المشتريات في شركتك", orders:"أوامر الشراء", agents:"حالة الوكلاء", inventory:"المخزون", payables:"فواتير الحسابات", quick:"إجراءات سريعة", newPO:"إنشاء أمر شراء", tasks:"إدارة الموظفين", upload:"إدارة المخزون", show:"عرض الكل", loading:"جارٍ تحميل بيانات الشركة…", empty:"لا توجد سجلات حالياً", retry:"تحديث", error:"تعذر تحميل بعض بيانات اللوحة", due:"تاريخ الاحتياج", supplier:"المورد", status:"الحالة", request:"الطلب", count:"سجل", noData:"لا توجد بيانات متاحة" },
  en: { title:"Dashboard", subtitle:"Live overview of your company's procurement operations", orders:"Purchase orders", agents:"Agent status", inventory:"Inventory", payables:"Accounts payable", quick:"Quick actions", newPO:"Create purchase order", tasks:"Manage employees", upload:"Open inventory", show:"Show all", loading:"Loading company data…", empty:"No records yet", retry:"Refresh", error:"Some dashboard data could not be loaded", due:"Required date", supplier:"Supplier", status:"Status", request:"Request", count:"records", noData:"No data available" },
  fr: { title:"Tableau de bord", subtitle:"Vue en direct des achats de votre entreprise", orders:"Bons de commande", agents:"État des agents", inventory:"Stocks", payables:"Comptabilité fournisseurs", quick:"Actions rapides", newPO:"Créer un bon de commande", tasks:"Gérer les employés", upload:"Ouvrir le stock", show:"Tout afficher", loading:"Chargement des données…", empty:"Aucun enregistrement", retry:"Actualiser", error:"Certaines données n'ont pas pu être chargées", due:"Date requise", supplier:"Fournisseur", status:"Statut", request:"Demande", count:"enregistrements", noData:"Aucune donnée" }
};

// Visibility mirrors backend authorization (hiding is UX only; the API
// enforces). READ_ROLES: app/procurement/quotations.py. Agents:
// agent_control.READ_ROLES. Finance: accounts.CLERK_ROLES. PO create:
// manual_purchase_orders.CREATE_ROLES. Employees: hr_workflow admin/hr.
const READ_ROLES = ["company_admin","company_admin_limited","procurement_manager","procurement_user","accounts_manager","accounts_clerk"];
const AGENT_ROLES = ["company_admin","procurement_manager","procurement_user"];
const FINANCE_ROLES = ["company_admin","accounts_manager","accounts_clerk"];
const PO_CREATE_ROLES = ["company_admin","procurement_manager","procurement_user"];
const EMPLOYEE_ROLES = ["company_admin","hr_manager"];
function rows(value) { return Array.isArray(value) ? value : Array.isArray(value?.items) ? value.items : Array.isArray(value?.data) ? value.data : []; }
function label(value) { return value ?? "—"; }
function statusText(item) { return item?.status || item?.request_status || item?.po_status || item?.approval_status || "—"; }

export default function DashboardOverview({ company, language="ar", role="viewer", isPlatformOwner=false, onNavigate }) {
  const t = { ...copy.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(copy[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const [data,setData] = useState({orders:[],agents:[],invoices:[]});
  const [loading,setLoading] = useState(true);
  const [error,setError] = useState("");
  const latestCompanyId = useRef(company?.id);
  latestCompanyId.current = company?.id;
  async function load() {
    if (!company?.id) { setData({orders:[],agents:[],invoices:[]}); setLoading(false); return; }
    // Clear previous company/role data first: a 403 or company switch must
    // never leave stale or other-company rows on screen.
    setData({orders:[],agents:[],invoices:[]});
    setLoading(true); setError("");
    const canSeeOrders = READ_ROLES.includes(role);
    const canSeeAgents = AGENT_ROLES.includes(role);
    const canSeeFinance = FINANCE_ROLES.includes(role);
    const tasks = [];
    if (canSeeOrders) tasks.push(getManualPurchaseOrders(company.id));
    if (canSeeAgents) tasks.push(getAgentControl(company.id));
    if (canSeeFinance) tasks.push(getAccountsInvoices(company.id));
    const requestCompanyId = company.id;
    const results = await Promise.allSettled(tasks);
    if (requestCompanyId !== latestCompanyId.current) return; // superseded by company switch
    let index = 0;
    const ordersResult = canSeeOrders ? results[index++] : null;
    const agentsResult = canSeeAgents ? results[index++] : null;
    const invoicesResult = canSeeFinance ? results[index++] : null;
    setData({
      orders: ordersResult?.status==="fulfilled" ? rows(ordersResult.value) : [],
      agents: agentsResult?.status==="fulfilled" ? rows(agentsResult.value?.agents) : [],
      invoices: invoicesResult?.status==="fulfilled" ? rows(invoicesResult.value) : []
    });
    if (results.some(x=>x.status==="rejected")) setError(t.error);
    setLoading(false);
  }
  useEffect(()=>{load();},[company?.id, role]);
  const total = useMemo(()=>data.orders.reduce((sum,x)=>sum+Number(x.total_amount||x.total||x.grand_total||0),0),[data.orders]);
  const agentActive = data.agents.filter(x=>!["not_reported","not_run","not_configured"].includes(x.status)).length;
  const canSeeOrders = READ_ROLES.includes(role);
  const canSeeAgents = AGENT_ROLES.includes(role);
  const canSeeFinance = FINANCE_ROLES.includes(role);
  const canCreatePO = PO_CREATE_ROLES.includes(role);
  const canManageEmployees = EMPLOYEE_ROLES.includes(role);
  const canOpenInventory = READ_ROLES.includes(role);
  const roleSubtitle = role === "hr_manager" ? (language==="ar" ? "مساحة الموارد البشرية — تابع وحدات الموظفين وطلبات الموارد البشرية" : language==="fr" ? "Espace RH — gérez les employés et les demandes RH" : "HR workspace — manage employees and HR requests") : role === "accounts_manager" || role === "accounts_clerk" ? (language==="ar" ? "مساحة مالية — ملخص الحسابات والذمم" : language==="fr" ? "Espace financier — comptes et créances" : "Finance workspace — accounts and receivables") : role === "viewer" || role === "requester" ? (language==="ar" ? "مساحة محدودة — تظهر فقط الأقسام المصرح بها لدورك" : language==="fr" ? "Espace limité — seules les sections autorisées pour votre rôle sont affichées" : "Limited workspace — only sections permitted for your role are shown") : t.subtitle;
  const overdue = data.invoices.filter(x=>String(x.status||"").toLowerCase().includes("overdue")).length;
  const dateOf = x => x.required_date || x.delivery_date || x.expected_delivery_date || x.created_at;
  const orderNo = x => x.po_number || x.order_number || x.reference || x.id;
  const supplier = x => x.supplier_name || x.supplier?.name || x.vendor_name || x.supplier || "—";
  return <div className="nova-dashboard" dir={rtl?"rtl":"ltr"}>
    <div className="nova-dash-heading"><div><h1>{(NOVA_MODULE_TITLES[language]?.dashboard || t.title)}</h1>{!isPlatformOwner && <p>{roleSubtitle}</p>}</div></div>
    {error && <div className="nova-dash-error" role="status"><AlertCircle size={16}/>{t.error}</div>}
    {loading ? <div className="nova-dash-loading"><span className="nova-dash-spinner"/>{t.loading}</div> : <>
      <div className="nova-dash-grid">
        {canSeeOrders && <section className="nova-dash-card nova-dash-main-card"><div className="nova-dash-card-head"><span>{t.orders}</span><ShoppingCart size={18}/></div><strong className="nova-dash-total">{total.toLocaleString(undefined,{maximumFractionDigits:2})} {company.currency||"AED"}</strong><div className="nova-dash-sub">{data.orders.length} {t.count}</div><div className="nova-dash-list-head"><b>{t.due}</b><b>PO #</b><b>{t.supplier}</b><b>{t.status}</b></div>{data.orders.slice(0,10).map((x,i)=><div className="nova-dash-row" key={x.id||i}><span>{label(dateOf(x))=== "—" ? "—" : new Date(dateOf(x)).toLocaleDateString()}</span><button className="nova-dash-link" onClick={()=>onNavigate("purchaseOrders")}>{label(orderNo(x))}</button><span>{supplier(x)}</span><em>{statusText(x)}</em></div>)}{!data.orders.length&&<p className="nova-dash-empty">{t.empty}</p>}<button className="nova-dash-show" onClick={()=>onNavigate("purchaseOrders")}>{t.show} <ArrowUpRight size={14}/></button></section>}
        
        {canSeeAgents && <section className="nova-dash-card"><div className="nova-dash-card-head"><span>{t.agents}</span><Bot size={18}/></div><strong className="nova-dash-total">{agentActive}/6</strong><div className="nova-dash-sub">{t.agents}</div><div className="nova-dash-agent-list">{data.agents.map(a=><div key={a.agent_key}><span>{a.name}</span><em>{a.status_detail||a.status||t.noData}</em></div>)}</div><button className="nova-dash-show" onClick={()=>onNavigate("agents")}>{t.show} <ArrowUpRight size={14}/></button></section>}
        {canSeeFinance && <section className="nova-dash-card"><div className="nova-dash-card-head"><span>{t.payables}</span><FileText size={18}/></div><strong className="nova-dash-total">{data.invoices.length}</strong><div className="nova-dash-sub">{overdue} overdue</div><button className="nova-dash-show" onClick={()=>onNavigate("accounts")}>{t.show} <ArrowUpRight size={14}/></button></section>}
      </div>
      {(canCreatePO || canManageEmployees || canOpenInventory) && <aside className="nova-dash-quick"><h3>{t.quick}</h3>{canCreatePO && <button onClick={()=>onNavigate("purchaseOrders")}><Plus size={16}/>{t.newPO}</button>}{canManageEmployees && <button onClick={()=>onNavigate("employees")}><Plus size={16}/>{t.tasks}</button>}{canOpenInventory && <button onClick={()=>onNavigate("inventory")}><Boxes size={16}/>{t.upload}</button>}</aside>}
      {role === "hr_manager" && <section className="nova-dash-card"><div className="nova-dash-card-head"><span>{language==="ar" ? "الموارد البشرية" : language==="fr" ? "Ressources humaines" : "Human resources"}</span><FileText size={18}/></div><p>{language==="ar" ? "استخدم وحدات الموظفين والموارد البشرية لإدارة السجلات والطلبات وفق صلاحياتك." : language==="fr" ? "Utilisez les espaces Employés et RH pour gérer les dossiers et demandes selon vos autorisations." : "Use the Employees and Human Resources workspaces to manage records and requests within your permissions."}</p><button className="nova-dash-show" onClick={()=>onNavigate("employees")}>{language==="ar" ? "فتح الموظفين" : language==="fr" ? "Ouvrir les employés" : "Open employees"} <ArrowUpRight size={14}/></button></section>}
    </>}
  </div>;
}
