import { useEffect, useMemo, useState } from "react";
import { Search, RefreshCw, LoaderCircle, History, TrendingUp } from "lucide-react";
import { getPurchaseOrders } from "./services/awards";
import { getManualPurchaseOrders } from "./services/manualPurchaseOrders";

const labels = {
  ar: {
    title: "آخر سعر للمنتج",
    subtitle: "آخر سعر شراء فعلي مسجل في أوامر الشراء الصادرة",
    search: "ابحث برقم المنتج أو الوصف...",
    itemNo: "رقم المنتج",
    product: "المنتج / المادة",
    unit: "الوحدة",
    price: "آخر سعر شراء",
    supplier: "المورد",
    date: "تاريخ الإصدار",
    po: "رقم أمر الشراء",
    refresh: "تحديث الأسعار",
    loading: "جارٍ تحميل سجل أوامر الشراء...",
    empty: "لا توجد منتجات في دليل المواد.",
    noPrice: "لا يوجد سعر شراء مسجل",
    noResults: "لا توجد نتائج مطابقة",
    error: "تعذر تحميل أسعار الشراء",
    result: "عدد المنتجات",
    history: "يعتمد السعر على أحدث أمر شراء صادر فقط. المسودات والأوامر الملغاة لا تدخل في الحساب.",
  },
  en: {
    title: "Last Purchase Price",
    subtitle: "Latest actual purchase price recorded in issued purchase orders",
    search: "Search by item number or description...",
    itemNo: "Item No.",
    product: "Product / Material",
    unit: "Unit",
    price: "Last purchase price",
    supplier: "Supplier",
    date: "Issue date",
    po: "Purchase order",
    refresh: "Refresh prices",
    loading: "Loading purchase order history...",
    empty: "There are no products in the item catalog.",
    noPrice: "No purchase price recorded",
    noResults: "No matching products",
    error: "Unable to load purchase prices",
    result: "Products",
    history: "Prices are based only on the latest issued purchase order. Draft and cancelled orders are excluded.",
  },
  fr: {
    title: "Dernier prix d'achat",
    subtitle: "Dernier prix réel enregistré dans les bons de commande émis",
    search: "Rechercher par numéro ou description...",
    itemNo: "N° article",
    product: "Produit / Matériau",
    unit: "Unité",
    price: "Dernier prix d'achat",
    supplier: "Fournisseur",
    date: "Date d'émission",
    po: "Bon de commande",
    refresh: "Actualiser les prix",
    loading: "Chargement de l'historique des commandes...",
    empty: "Aucun article dans le catalogue.",
    noPrice: "Aucun prix d'achat enregistré",
    noResults: "Aucun résultat correspondant",
    error: "Impossible de charger les prix d'achat",
    result: "Articles",
    history: "Le prix repose uniquement sur le dernier bon de commande émis. Les brouillons et commandes annulées sont exclus.",
  },
};

const normalize = (value) => String(value ?? "").normalize("NFKC").trim().replace(/\s+/g, " ").toLocaleLowerCase();

function formatDate(value, language) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(language === "ar" ? "ar-AE" : language === "fr" ? "fr-FR" : "en-GB", {
    year: "numeric", month: "short", day: "2-digit",
  }).format(date);
}

function issuedDate(order) {
  return order.issued_at || order.created_at || null;
}

function isIssued(order) {
  return String(order.status || "").toLowerCase() === "issued";
}

export default function LastPurchasePrices({ company, items = [], language = "ar" }) {
  const t = labels[language] || labels.ar;
  const rtl = language === "ar";
  const [orders, setOrders] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [search, setSearch] = useState("");
  const [error, setError] = useState("");

  async function loadPrices(showRefresh = false) {
    if (!company?.id) {
      setOrders([]);
      setLoading(false);
      return;
    }
    if (showRefresh) setRefreshing(true);
    else setLoading(true);
    setError("");
    try {
      const results = await Promise.allSettled([
        getPurchaseOrders(company.id, 200, 0),
        getManualPurchaseOrders(company.id, 200, 0),
      ]);
      const failed = results.every((result) => result.status === "rejected");
      if (failed) throw results[0].reason || results[1].reason || new Error(t.error);
      const legacy = results[0].status === "fulfilled" && Array.isArray(results[0].value) ? results[0].value : [];
      const manual = results[1].status === "fulfilled" && Array.isArray(results[1].value) ? results[1].value : [];
      setOrders([...legacy, ...manual].filter(isIssued));
      if (results.some((result) => result.status === "rejected")) {
        setError(language === "ar" ? "تعذر تحميل أحد مصدري أوامر الشراء؛ قد تكون النتائج غير مكتملة." : "One purchase order source could not be loaded; results may be incomplete.");
      }
    } catch (err) {
      setError(err.message || t.error);
      setOrders([]);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }

  useEffect(() => {
    loadPrices();
  }, [company?.id]);

  const latestByProduct = useMemo(() => {
    const latest = new Map();
    const sorted = [...orders].sort((a, b) => new Date(issuedDate(b) || 0) - new Date(issuedDate(a) || 0));
    for (const order of sorted) {
      for (const line of Array.isArray(order.items) ? order.items : []) {
        const descriptionKey = normalize(line.item_description);
        if (!descriptionKey) continue;
        const current = latest.get(descriptionKey);
        if (!current) latest.set(descriptionKey, { ...line, order });
      }
    }
    return latest;
  }, [orders]);

  const rows = useMemo(() => {
    const term = normalize(search);
    return items
      .filter((item) => !term || normalize(item.item_no).includes(term) || normalize(item.description).includes(term))
      .map((item) => {
        const price = latestByProduct.get(normalize(item.description)) || latestByProduct.get(normalize(item.item_no)) || null;
        return { item, price };
      });
  }, [items, latestByProduct, search]);

  const styles = `
    .nova-last-prices{margin:14px 0;color:var(--text-primary,inherit);font-size:12px}
    .nova-last-prices *{box-sizing:border-box}
    .nlp-head,.nlp-tools{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
    .nlp-head h3{margin:0 0 4px;font-size:17px}.nlp-head p{margin:0;opacity:.7}
    .nlp-search{display:flex;align-items:center;gap:8px;flex:1 1 250px;max-width:520px;padding:0 10px;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:6px}
    .nlp-search input{width:100%;height:38px;border:0;outline:0;background:transparent;color:inherit;font:inherit}
    .nlp-btn{height:34px;padding:0 11px;display:inline-flex;align-items:center;gap:6px;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:5px;background:transparent;color:inherit;font:inherit;cursor:pointer}
    .nlp-btn:disabled{opacity:.55;cursor:wait}
    .nlp-table-wrap{overflow:auto;margin-top:12px;border:1px solid var(--border-color,rgba(130,130,150,.2));border-radius:7px}
    .nlp-table{width:100%;min-width:850px;border-collapse:collapse}
    .nlp-table th,.nlp-table td{padding:10px 12px;border-bottom:1px solid var(--border-color,rgba(130,130,150,.15));text-align:start;white-space:nowrap}
    .nlp-table th{background:var(--surface-2,#f3f4f6);font-weight:750}
    .nlp-price{font-weight:800;color:var(--success,#16865d);font-variant-numeric:tabular-nums}
    .nlp-muted{opacity:.65}
    .nlp-note{margin-top:10px;padding:9px 11px;border-radius:6px;background:var(--surface-2,rgba(120,120,140,.06));opacity:.8}
    .nlp-state{padding:24px;text-align:center;opacity:.75}
    .nlp-spinner{animation:nlp-spin .8s linear infinite;vertical-align:middle}
    @keyframes nlp-spin{to{transform:rotate(360deg)}}
  `;

  return <section className="nova-last-prices" dir={rtl ? "rtl" : "ltr"}>
    <style>{styles}</style>
    <div className="nlp-head">
      <div><h3><History size={17} style={{verticalAlign:"middle",marginInlineEnd:6}}/>{t.title}</h3><p>{t.subtitle}</p></div>
      <span className="nlp-muted">{t.result}: {rows.length}</span>
    </div>
    <div className="nlp-tools" style={{marginTop:12}}>
      <label className="nlp-search"><Search size={15}/><input type="search" value={search} onChange={(event)=>setSearch(event.target.value)} placeholder={t.search}/></label>
      <button type="button" className="nlp-btn" onClick={()=>loadPrices(true)} disabled={loading || refreshing}><RefreshCw size={14} className={refreshing ? "nlp-spinner" : ""}/>{t.refresh}</button>
    </div>
    {error && <p role="alert" style={{color:"var(--danger,#c65d6a)"}}>{error}</p>}
    {loading ? <div className="nlp-state"><LoaderCircle className="nlp-spinner" size={18}/> {t.loading}</div> : !items.length ? <div className="nlp-state">{t.empty}</div> : !rows.length ? <div className="nlp-state">{t.noResults}</div> : (
      <div className="nlp-table-wrap"><table className="nlp-table">
        <thead><tr><th>{t.itemNo}</th><th>{t.product}</th><th>{t.unit}</th><th>{t.price}</th><th>{t.supplier}</th><th>{t.date}</th><th>{t.po}</th></tr></thead>
        <tbody>{rows.map(({item,price})=><tr key={item.id}>
          <td><strong>{item.item_no}</strong></td><td>{item.description}</td><td>{item.unit}</td>
          <td>{price ? <span className="nlp-price">{Number(price.unit_price).toLocaleString(language === "ar" ? "ar-AE" : language === "fr" ? "fr-FR" : "en-GB",{minimumFractionDigits:2,maximumFractionDigits:4})} {price.currency || price.order.currency || company?.currency || ""}</span> : <span className="nlp-muted">{t.noPrice}</span>}</td>
          <td>{price?.order.supplier_name_snapshot || "—"}</td><td>{formatDate(price ? issuedDate(price.order) : null,language)}</td><td>{price?.order.po_number || "—"}</td>
        </tr>)}</tbody>
      </table></div>
    )}
    <div className="nlp-note"><TrendingUp size={14} style={{verticalAlign:"middle",marginInlineEnd:5}}/>{t.history}</div>
  </section>;
}
