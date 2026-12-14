import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useEffect, useMemo, useState } from "react";
import LastPurchasePrices from "./LastPurchasePrices";
import { createMaterialCatalogItem, updateMaterialCatalogItem, deleteMaterialCatalogItem, updateMaterialCatalogSettings, getMaterialCatalog } from "./services/api";
import { loadSharedMaterialCatalog } from "./services/materialCatalog";
import { Boxes, Plus, Search, Pencil, Trash2, X, ArrowUpDown, LoaderCircle } from "lucide-react";

const BASE_UNITS = [
  "pcs", "kg", "g", "ton", "l", "ml", "m", "m2", "m3", "box",
  "pack", "roll", "set", "pair", "sheet", "drum", "bag", "carton",
  "hr", "day", "lot",
];

const copy = {
  ar: {
    title: "المواد / البنود", subtitle: "إدارة دليل المواد والبنود", materialCategory: "فئة الصنف", addCategory: "إضافة فئة", categoryPlaceholder: "اختر الفئة أو أضف فئة جديدة",
    create: "إضافة بند", itemNo: "رقم البند / SKU", description: "الوصف",
    unit: "الوحدة", search: "ابحث برقم البند أو الوصف...",
    save: "حفظ", cancel: "إلغاء", edit: "تعديل", remove: "حذف",
    empty: "لا توجد بنود بعد", noResults: "لا توجد نتائج مطابقة",
    loading: "جارٍ تحميل البنود...", required: "يرجى إدخال رقم البند والوصف والوحدة.",
    confirmDelete: "هل تريد حذف هذا البند؟", custom: "إضافة وحدة جديدة...",
    customPlaceholder: "اكتب الوحدة الجديدة", duplicate: "رقم البند مستخدم بالفعل.",
    active: "نشط", count: "عدد البنود", lastPrice: "آخر سعر للمنتج", catalog: "المنتجات", storageError: "تعذر الاتصال بالخادم أو حفظ دليل المواد المشترك.",
  },
  en: {
    title: "Items / Materials", subtitle: "Manage your item and material catalog", materialCategory: "Material Category", addCategory: "Add category", categoryPlaceholder: "Select or add a category",
    create: "Create item", itemNo: "Item No. / SKU", description: "Description",
    unit: "Unit", search: "Search by item number or description...",
    save: "Save", cancel: "Cancel", edit: "Edit", remove: "Delete",
    empty: "No items yet", noResults: "No matching items",
    loading: "Loading items...", required: "Enter item number, description and unit.",
    confirmDelete: "Delete this item?", custom: "Add a new unit...",
    customPlaceholder: "Enter new unit", duplicate: "This item number already exists.",
    active: "Active", count: "Items", lastPrice: "Last Purchase Price", catalog: "Products", storageError: "Could not connect to the server or save the shared material catalog.",
  },
  fr: {
    title: "Articles / Matériaux", subtitle: "Gérer le catalogue des articles et matériaux", materialCategory: "Catégorie de matériau", addCategory: "Ajouter une catégorie", categoryPlaceholder: "Choisir ou ajouter une catégorie",
    create: "Créer un article", itemNo: "N° d'article / SKU", description: "Description",
    unit: "Unité", search: "Rechercher par numéro ou description...",
    save: "Enregistrer", cancel: "Annuler", edit: "Modifier", remove: "Supprimer",
    empty: "Aucun article", noResults: "Aucun résultat correspondant",
    loading: "Chargement des articles...", required: "Saisissez le numéro, la description et l'unité.",
    confirmDelete: "Supprimer cet article ?", custom: "Ajouter une unité...",
    customPlaceholder: "Saisir la nouvelle unité", duplicate: "Ce numéro d'article existe déjà.",
    active: "Actif", count: "Articles", lastPrice: "Dernier prix d'achat", catalog: "Produits", storageError: "Impossible de joindre le serveur ou d'enregistrer le catalogue partagé.",
  },
};

const normalize = (value) => String(value ?? "").normalize("NFKC").trim().toLocaleLowerCase();

export default function ItemsManagement({ company, language = "ar", readOnly = false }) {
  const t = { ...copy.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(copy[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const [items, setItems] = useState([]);
  const [units, setUnits] = useState(BASE_UNITS);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState("");
  const [itemNo, setItemNo] = useState("");
  const [description, setDescription] = useState("");
  const [unit, setUnit] = useState("pcs");
  const [materialCategory, setMaterialCategory] = useState("");
  const [customCategory, setCustomCategory] = useState("");
  const [categories, setCategories] = useState([]);
  const [customUnit, setCustomUnit] = useState("");
  const [sortBy, setSortBy] = useState("item_no");
  const [sortDirection, setSortDirection] = useState("asc");
  const [error, setError] = useState("");
  const [activeTab, setActiveTab] = useState("catalog");

  useEffect(() => {
    let active = true;
    const load = async () => {
      if (!company?.id) { setItems([]); setLoading(false); return; }
      setLoading(true);
      try {
        const catalog = await loadSharedMaterialCatalog(company.id);
        if (!active) return;
        setItems(catalog.items.filter((item) => item.is_active !== false));
        setUnits(catalog.units);
        setCategories(catalog.categories);
        setError("");
      } catch (err) {
        if (active) setError(err?.message || t.storageError);
      } finally {
        if (active) setLoading(false);
      }
    };
    load();
    const refresh = () => load();
    window.addEventListener("nova:items-updated", refresh);
    window.addEventListener("focus", refresh);
    return () => {
      active = false;
      window.removeEventListener("nova:items-updated", refresh);
      window.removeEventListener("focus", refresh);
    };
  }, [company?.id, t.storageError]);

  const filteredItems = useMemo(() => {
    const term = normalize(search);
    return [...items]
      .filter((item) => !term || normalize(item.item_no).includes(term) || normalize(item.description).includes(term))
      .sort((a, b) => {
        const comparison = String(a[sortBy] || "").localeCompare(String(b[sortBy] || ""), undefined, { numeric: true, sensitivity: "base" });
        return sortDirection === "asc" ? comparison : -comparison;
      });
  }, [items, search, sortBy, sortDirection]);

  async function persist(nextItems, nextUnits = units, nextCategories = categories) {
    if (readOnly) return false;
    try {
      const previousById = new Map(items.map((item) => [String(item.id), item]));
      const nextIds = new Set(nextItems.map((item) => String(item.id)));
      for (const item of nextItems) {
        const previous = previousById.get(String(item.id));
        const payload = {
          item_no: item.item_no,
          description: item.description,
          unit: item.unit,
          material_category: item.material_category || item.category || null,
          is_active: item.is_active !== false,
        };
        if (!previous) await createMaterialCatalogItem(company.id, payload);
        else if (["item_no", "description", "unit", "material_category", "category", "is_active"].some((key) => (previous[key] || "") !== (item[key] || ""))) {
          await updateMaterialCatalogItem(company.id, item.id, payload);
        }
      }
      for (const previous of items) {
        if (!nextIds.has(String(previous.id))) await deleteMaterialCatalogItem(company.id, previous.id);
      }
      await updateMaterialCatalogSettings(company.id, { categories: nextCategories, units: nextUnits });
      const catalog = await getMaterialCatalog(company.id);
      setItems((catalog.items || []).filter((item) => item.is_active !== false));
      setUnits([...new Set([...BASE_UNITS, ...(catalog.units || [])])]);
      setCategories(catalog.categories || []);
      window.dispatchEvent(new CustomEvent("nova:items-updated", { detail: { companyId: company.id } }));
      setError("");
      return true;
    } catch (err) {
      setError(err?.message || t.storageError);
      return false;
    }
  }

  function resetForm() {
    setFormOpen(false);
    setEditingId("");
    setItemNo("");
    setDescription("");
    setUnit("pcs");
    setCustomUnit("");
    setMaterialCategory("");
    setCustomCategory("");
  }

  function openEdit(item) {
    if (readOnly) return;
    setEditingId(item.id);
    setItemNo(item.item_no);
    setDescription(item.description);
    setUnit(item.unit);
    setCustomUnit("");
    setMaterialCategory(item.material_category || item.category || "");
    setCustomCategory("");
    setFormOpen(true);
    setError("");
  }

  async function saveItem(event) {
    event.preventDefault();
    if (readOnly) return;
    const number = itemNo.trim();
    const details = description.trim();
    const selectedUnit = (customUnit.trim() || unit).trim();
    const selectedCategory = (customCategory.trim() || materialCategory).trim();
    if (!number || !details || !selectedUnit) {
      setError(t.required);
      return;
    }
    if (items.some((item) => normalize(item.item_no) === normalize(number) && item.id !== editingId)) {
      setError(t.duplicate);
      return;
    }
    const nextUnits = [...new Set([...units, selectedUnit])];
    const now = new Date().toISOString();
    const record = { id: editingId || (globalThis.crypto?.randomUUID?.() || "item-" + Date.now()), item_no: number, description: details, unit: selectedUnit, material_category: selectedCategory, category: selectedCategory, updated_at: now };
    const nextItems = editingId
      ? items.map((item) => item.id === editingId ? record : item)
      : [{ ...record, created_at: now }, ...items];
    const nextCategories = [...new Set([...categories, selectedCategory].filter(Boolean))];
    if (await persist(nextItems, nextUnits, nextCategories)) resetForm();
  }

  async function deleteItem(id) {
    if (readOnly || !window.confirm(t.confirmDelete)) return;
    await persist(items.filter((item) => item.id !== id));
  }

  function toggleSort(column) {
    if (sortBy === column) setSortDirection((current) => current === "asc" ? "desc" : "asc");
    else { setSortBy(column); setSortDirection("asc"); }
  }

  const styles = `
    .nova-items{color:var(--text-primary,inherit);margin:14px 0;font-size:12px}
    .nova-items *{box-sizing:border-box}
    .nova-items-head,.nova-items-actions{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
    .nova-items-head h2{margin:0 0 4px;font-size:18px}.nova-items-head p{margin:0;opacity:.7;font-size:12px}
    .nova-items-btn{height:32px;padding:0 11px;display:inline-flex;align-items:center;justify-content:center;gap:6px;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:4px;background:var(--card-bg,transparent);color:inherit;font:inherit;font-size:12px;cursor:pointer}
    .nova-items-btn.primary{background:#10B981;border-color:#10B981;color:#fff;font-weight:700}
    .nova-items-btn.danger{color:#dc6868}
    .nova-items-search{display:flex;align-items:center;gap:8px;margin:14px 0;padding:0 11px;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:6px;background:var(--input-bg,transparent)}
    .nova-items-search input{width:100%;height:38px;border:0;outline:0;background:transparent;color:inherit;font:inherit}
    .nova-items-form{padding:15px;margin:12px 0;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:8px;background:var(--card-bg,rgba(120,120,140,.04))}
    .nova-items-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
    .nova-items-field{display:flex;flex-direction:column;gap:6px;min-width:0}.nova-items-field label{font-weight:700}
    .nova-items-field input,.nova-items-field select{height:37px;padding:0 10px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:5px;background:var(--input-bg,transparent);color:inherit;font:inherit}
    .nova-items-table-wrap{overflow:auto;margin-top:12px;border:1px solid var(--border-color,rgba(130,130,150,.2));border-radius:7px}
    .nova-items table{width:100%;min-width:760px;border-collapse:collapse}
    .nova-items th,.nova-items td{height:48px;padding:7px 12px;border-bottom:1px solid var(--border-color,rgba(130,130,150,.15));text-align:start}
    .nova-items th{background:var(--surface-2,#f3f4f6);font-weight:750;white-space:nowrap}
    .nova-items tbody tr:nth-child(even){background:#F9FAFB;color:#1f2937}
    .nova-items-tabs{display:flex;gap:6px;margin:14px 0 10px;border-bottom:1px solid var(--border-color,rgba(130,130,150,.2));padding-bottom:7px}.nova-items-tabs button{padding:7px 12px;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:5px;background:transparent;color:inherit;font:inherit;cursor:pointer}.nova-items-tabs button.active{background:var(--accent,#6752d5);border-color:var(--accent,#6752d5);color:#fff;font-weight:750}
    .nova-items-badge{display:inline-flex;padding:4px 8px;border-radius:14px;background:rgba(16,185,129,.12);color:#059669;font-weight:700;font-size:10px}
    .nova-items-empty{text-align:center;padding:28px;color:var(--muted,#888)}
    .nova-items-error{margin:10px 0;padding:10px;border-radius:6px;background:rgba(220,65,65,.1);color:#d65b5b}
    .nova-items-spinner{display:inline-flex;align-items:center;gap:8px;padding:20px}.nova-items-spinner svg{animation:nova-items-spin 1s linear infinite}
    @keyframes nova-items-spin{to{transform:rotate(360deg)}}
    @media(max-width:700px){.nova-items-grid{grid-template-columns:1fr}.nova-items-head{align-items:flex-start}.nova-items-head .nova-items-btn{width:100%}}
  `;

  return (
    <>
      <style>{styles}</style>
      <section className="nova-items" dir={rtl ? "rtl" : "ltr"}>
        <div className="nova-items-head">
          <div><h2>{(NOVA_MODULE_TITLES[language]?.items || t.title)}</h2><p>{t.subtitle} · {items.length} {t.count}</p></div>
          {activeTab === "catalog" && !readOnly && <button type="button" className="nova-items-btn primary" onClick={() => { resetForm(); setFormOpen(true); }}><Plus size={15}/>{t.create}</button>}
        </div>
        <div className="nova-items-tabs" role="tablist" aria-label={rtl ? "قسم المنتجات" : "Product views"}>
          <button type="button" role="tab" aria-selected={activeTab === "catalog"} className={activeTab === "catalog" ? "active" : ""} onClick={() => setActiveTab("catalog")}>{t.catalog}</button>
          <button type="button" role="tab" aria-selected={activeTab === "last-price"} className={activeTab === "last-price" ? "active" : ""} onClick={() => setActiveTab("last-price")}>{t.lastPrice}</button>
        </div>
        {activeTab === "last-price" ? <LastPurchasePrices company={company} items={items} language={language}/> : <>
        {error && <div className="nova-items-error" role="alert">{error}</div>}
        <div className="nova-items-search"><Search size={16}/><input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder={t.search} aria-label={t.search}/></div>
        {!readOnly && formOpen && <form className="nova-items-form" onSubmit={saveItem}>
          <div className="nova-items-grid">
            <div className="nova-items-field"><label>{t.itemNo} *</label><input value={itemNo} onChange={(event) => setItemNo(event.target.value)} maxLength={80} required/></div>
            <div className="nova-items-field"><label>{t.description} *</label><input value={description} onChange={(event) => setDescription(event.target.value)} maxLength={500} required/></div>
            <div className="nova-items-field"><label>{t.unit} *</label>
              <select value={unit} onChange={(event) => { setUnit(event.target.value); setCustomUnit(""); }}>
                {units.map((value) => <option key={value} value={value}>{value}</option>)}
                <option value="__custom__">{t.custom}</option>
              </select>
              {unit === "__custom__" && <input value={customUnit} onChange={(event) => setCustomUnit(event.target.value)} placeholder={t.customPlaceholder} maxLength={30} required/>}
            </div>
            <div className="nova-items-field"><label>{t.materialCategory}</label>
              <select value={materialCategory} onChange={(event) => { setMaterialCategory(event.target.value); setCustomCategory(""); }}>
                <option value="">{t.categoryPlaceholder}</option>
                {categories.map((value) => <option key={value} value={value}>{value}</option>)}
                <option value="__custom__">{t.addCategory}</option>
              </select>
              {materialCategory === "__custom__" && <input value={customCategory} onChange={(event) => setCustomCategory(event.target.value)} placeholder={t.categoryPlaceholder} maxLength={120} required/>}
            </div>
          </div>
          <div className="nova-items-actions" style={{justifyContent:"flex-end",marginTop:12}}>
            <button type="button" className="nova-items-btn" onClick={resetForm}><X size={14}/>{t.cancel}</button>
            <button type="submit" className="nova-items-btn primary"><Plus size={14}/>{t.save}</button>
          </div>
        </form>}
        {loading ? <div className="nova-items-spinner"><LoaderCircle size={18}/>{t.loading}</div> : filteredItems.length === 0 ? <div className="nova-items-empty"><Boxes size={25}/><p>{search ? t.noResults : t.empty}</p></div> : (
          <div className="nova-items-table-wrap"><table>
            <thead><tr>
              <th><button type="button" className="nova-items-btn" onClick={() => toggleSort("item_no")}>{t.itemNo}<ArrowUpDown size={12}/></button></th>
              <th><button type="button" className="nova-items-btn" onClick={() => toggleSort("description")}>{t.description}<ArrowUpDown size={12}/></button></th>
              <th>{t.unit}</th><th>{t.materialCategory}</th><th>{t.active}</th><th>{t.edit}</th>
            </tr></thead>
            <tbody>{filteredItems.map((item) => <tr key={item.id}>
              <td><strong>{item.item_no}</strong></td><td>{item.description}</td><td><span className="nova-items-badge">{item.unit}</span></td><td>{item.material_category || item.category || "—"}</td><td><span className="nova-items-badge">{t.active}</span></td>
              <td>{!readOnly && <div className="nova-items-actions"><button type="button" className="nova-items-btn" onClick={() => openEdit(item)}><Pencil size={13}/>{t.edit}</button><button type="button" className="nova-items-btn danger" onClick={() => deleteItem(item.id)}><Trash2 size={13}/>{t.remove}</button></div>}</td>
            </tr>)}</tbody>
          </table></div>
        )}
        </>}
      </section>
    </>
  );
}
