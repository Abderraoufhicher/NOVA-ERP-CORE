import { useEffect, useState } from "react";
import {
  getSuppliers, getSupplierCategories, createSupplierCategory,
  getSupplierCategoryAssignments, assignSupplierCategories,
} from "./services/api";

export default function SupplierCategoriesPanel({ company, language = "en", readOnly = false }) {
  const ar = language === "ar";
  const fr = language === "fr";
  const words = {
    title: ar ? "تصنيفات الموردين" : fr ? "Catégories fournisseurs" : "Supplier categories",
    hint: ar ? "أنشئ تصنيفاتك ثم اربط كل مورد بتخصص واحد أو أكثر." : fr ? "Créez vos catégories et affectez chaque fournisseur à une ou plusieurs spécialités." : "Create your own categories and assign each supplier to one or more specialties.",
    add: ar ? "إضافة تصنيف" : fr ? "Ajouter" : "Add category",
    name: ar ? "اسم التصنيف (مثل الحديد)" : fr ? "Nom de catégorie (ex. acier)" : "Category name (e.g. Steel)",
    supplier: ar ? "اختر المورد" : fr ? "Choisir un fournisseur" : "Select supplier",
    save: ar ? "حفظ التصنيفات" : fr ? "Enregistrer" : "Save assignments",
    empty: ar ? "لا توجد تصنيفات بعد." : fr ? "Aucune catégorie." : "No categories yet.",
    success: ar ? "تم حفظ التصنيفات." : fr ? "Catégories enregistrées." : "Categories saved.",
    error: ar ? "تعذر تحميل البيانات أو حفظها." : fr ? "Impossible de charger ou enregistrer." : "Could not load or save the category data.",
  };
  const [categories, setCategories] = useState([]);
  const [suppliers, setSuppliers] = useState([]);
  const [supplierId, setSupplierId] = useState("");
  const [selected, setSelected] = useState([]);
  const [newName, setNewName] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  async function load() {
    if (!company?.id) return;
    try {
      const [cats, vendors] = await Promise.all([getSupplierCategories(company.id), getSuppliers(company.id)]);
      setCategories(Array.isArray(cats) ? cats : []);
      setSuppliers(Array.isArray(vendors) ? vendors : []);
    } catch (e) { setError(e.message || words.error); }
  }
  useEffect(() => { load(); }, [company?.id]);
  useEffect(() => {
    let live = true;
    async function readAssignments() {
      if (!supplierId || !company?.id) { setSelected([]); return; }
      try {
        const ids = await getSupplierCategoryAssignments(company.id, supplierId);
        if (live) setSelected(Array.isArray(ids) ? ids : []);
      } catch (e) { if (live) setError(e.message || words.error); }
    }
    readAssignments();
    return () => { live = false; };
  }, [supplierId, company?.id]);

  async function addCategory() {
    if (readOnly) return;
    if (!newName.trim() || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await createSupplierCategory(company.id, { name: newName });
      setNewName(""); await load();
    } catch (e) { setError(e.message || words.error); }
    finally { setBusy(false); }
  }
  async function save() {
    if (readOnly) return;
    if (!supplierId || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await assignSupplierCategories(company.id, supplierId, selected);
      setNotice(words.success);
    } catch (e) { setError(e.message || words.error); }
    finally { setBusy(false); }
  }

  return <section className="nv-detail" aria-label={words.title}>
    <h3>{words.title}</h3>
    <p className="nv-note">{words.hint}</p>
    <div className="nv-command" style={{ marginTop: 8 }}>
      <input value={newName} onChange={e => setNewName(e.target.value)} placeholder={words.name} maxLength={120}/>
      {!readOnly && <button type="button" onClick={addCategory} disabled={busy || newName.trim().length < 2}>{words.add}</button>}
    </div>
    <div className="nv-command" style={{ marginTop: 10 }}>
      <select value={supplierId} onChange={e => setSupplierId(e.target.value)} style={{ minWidth: 240, padding: 8, background: "transparent", color: "inherit" }}>
        <option value="">{words.supplier}</option>
        {suppliers.map(v => <option key={v.id} value={v.id}>{v.supplier_code || ""} {v.name}</option>)}
      </select>
      {!readOnly && <button type="button" onClick={save} disabled={busy || !supplierId}>{words.save}</button>}
    </div>
    {!categories.length && <p>{words.empty}</p>}
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 8, marginTop: 10 }}>
      {categories.map(cat => <label key={cat.id} className="nv-command" style={{ justifyContent: "flex-start" }}>
        <input type="checkbox" checked={selected.includes(cat.id)} disabled={!supplierId} onChange={e => setSelected(old => e.target.checked ? [...old, cat.id] : old.filter(id => id !== cat.id))}/>
        <span>{cat.name}</span>
      </label>)}
    </div>
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
