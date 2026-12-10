
import { useEffect, useState } from "react";
import {
  Edit3,
  Ban,
  Save,
  X,
  Plus,
  Trash2,
  Loader2,
} from "lucide-react";

import {
  getManualPurchaseOrders,
  updateManualPurchaseOrder,
  cancelManualPurchaseOrder,
} from "./services/manualPurchaseOrders";

import {
  cancelPurchaseOrder,
  getPurchaseOrders,
} from "./services/awards";

const TEXT = {
  ar: {
    edit: "تعديل المسودة",
    cancel: "إلغاء أمر الشراء",
    editReason: "سبب التعديل",
    cancelReason: "سبب الإلغاء",
    save: "حفظ التعديلات",
    close: "إغلاق",
    add: "إضافة صنف",
    remove: "حذف",
    supplier: "رقم المورد",
    currency: "العملة",
    project: "المشروع",
    cost: "مركز التكلفة",
    payment: "شروط الدفع",
    delivery: "شروط التسليم",
    days: "مدة التوريد بالأيام",
    location: "موقع التسليم",
    description: "وصف الصنف",
    specification: "المواصفات",
    category: "تصنيف المادة",
    quantity: "الكمية",
    unit: "الوحدة",
    price: "سعر الوحدة",
    notes: "ملاحظات",
    tax: "الضريبة",
    discount: "الخصم",
    confirm: "هل أنت متأكد من إلغاء أمر الشراء؟ لا يمكن التراجع عن هذه العملية.",
    cancelled: "تم إلغاء أمر الشراء وتسجيل السبب.",
    updated: "تم تحديث المسودة وتسجيل التعديل.",
    required: "يرجى إدخال سبب لا يقل عن 3 أحرف.",
    failed: "تعذر تنفيذ العملية.",
    loading: "جارٍ تحميل بيانات الأمر...",
    noItems: "يجب إضافة صنف واحد على الأقل مع بيانات صحيحة.",
  },
  en: {
    edit: "Edit draft",
    cancel: "Cancel purchase order",
    editReason: "Reason for amendment",
    cancelReason: "Cancellation reason",
    save: "Save changes",
    close: "Close",
    add: "Add item",
    remove: "Remove",
    supplier: "Supplier ID",
    currency: "Currency",
    project: "Project",
    cost: "Cost center",
    payment: "Payment terms",
    delivery: "Delivery terms",
    days: "Delivery days",
    location: "Delivery location",
    description: "Item description",
    specification: "Specification",
    category: "Material category",
    quantity: "Quantity",
    unit: "Unit",
    price: "Unit price",
    notes: "Notes",
    tax: "Tax",
    discount: "Discount",
    confirm: "Cancel this purchase order? This action cannot be undone.",
    cancelled: "Purchase order cancelled and reason recorded.",
    updated: "Draft updated and amendment recorded.",
    required: "Enter a reason of at least 3 characters.",
    failed: "Could not complete the operation.",
    loading: "Loading order details...",
    noItems: "At least one valid item is required.",
  },
  fr: {
    edit: "Modifier le brouillon",
    cancel: "Annuler le bon",
    editReason: "Motif de modification",
    cancelReason: "Motif d'annulation",
    save: "Enregistrer",
    close: "Fermer",
    add: "Ajouter un article",
    remove: "Supprimer",
    supplier: "ID fournisseur",
    currency: "Devise",
    project: "Projet",
    cost: "Centre de coûts",
    payment: "Conditions de paiement",
    delivery: "Conditions de livraison",
    days: "Délai en jours",
    location: "Lieu de livraison",
    description: "Description",
    specification: "Spécifications",
    category: "Catégorie",
    quantity: "Quantité",
    unit: "Unité",
    price: "Prix unitaire",
    notes: "Notes",
    tax: "Taxe",
    discount: "Remise",
    confirm: "Annuler ce bon ? Cette action est irréversible.",
    cancelled: "Bon annulé et motif enregistré.",
    updated: "Brouillon modifié et historique enregistré.",
    required: "Saisissez un motif d'au moins 3 caractères.",
    failed: "Impossible d'effectuer l'opération.",
    loading: "Chargement du bon...",
    noItems: "Au moins un article valide est requis.",
  },
};

const blankItem = () => ({
  item_description: "",
  specification: "",
  category: "",
  quantity: "1",
  unit: "pcs",
  unit_price: "0",
  notes: "",
});

export default function PurchaseOrderActions({
  companyId,
  orderId,
  source = "rfq",
  status,
  language = "ar",
}) {
  const t = TEXT[language] || TEXT.ar;
  const rtl = language === "ar";

  const [mode, setMode] = useState("");
  const [resolvedStatus, setResolvedStatus] = useState(status || "");
  const [order, setOrder] = useState(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [reason, setReason] = useState("");

  const [form, setForm] = useState({
    supplier_id: "",
    currency: "AED",
    project_name: "",
    cost_center: "",
    payment_terms: "",
    delivery_terms: "",
    delivery_days: "",
    delivery_location: "",
    tax_amount: "0",
    discount_amount: "0",
    items: [blankItem()],
  });

  // Load the latest status from the correct PO source.
  useEffect(() => {
    let active = true;

    async function loadStatus() {
      if (!companyId || !orderId) return;

      try {
        const orders =
          source === "manual"
            ? await getManualPurchaseOrders(companyId)
            : await getPurchaseOrders(companyId);

        const found = Array.isArray(orders)
          ? orders.find(
              (item) => String(item.id) === String(orderId)
            )
          : null;

        if (active && found) {
          setResolvedStatus(found.status || "");
        }
      } catch {
        if (active) {
          setResolvedStatus(status || "");
        }
      }
    }

    loadStatus();

    return () => {
      active = false;
    };
  }, [companyId, orderId, source, status]);

  const canEdit =
    source === "manual" && resolvedStatus === "draft";

  const canCancel =
    resolvedStatus === "draft" || resolvedStatus === "issued";

  // Load the complete manual PO when the edit panel is opened.
  useEffect(() => {
    if (mode !== "edit" || order || !companyId) return;

    let active = true;

    async function loadOrder() {
      setLoading(true);
      setError("");

      try {
        const orders = await getManualPurchaseOrders(companyId);

        const found = Array.isArray(orders)
          ? orders.find(
              (item) => String(item.id) === String(orderId)
            )
          : null;

        if (!found) {
          throw new Error("Purchase order was not found.");
        }

        if (!active) return;

        setOrder(found);

        setForm({
          supplier_id: found.supplier_id || "",
          currency: found.currency || "AED",
          project_name: found.project_name || "",
          cost_center: found.cost_center || "",
          payment_terms: found.payment_terms_snapshot || "",
          delivery_terms: found.delivery_terms_snapshot || "",
          delivery_days:
            found.delivery_days_snapshot == null
              ? ""
              : String(found.delivery_days_snapshot),
          delivery_location: found.delivery_location_snapshot || "",
          tax_amount: String(found.tax_amount ?? 0),
          discount_amount: String(found.discount_amount ?? 0),
          items:
            Array.isArray(found.items) && found.items.length
              ? found.items.map((item) => ({
                  item_description: item.item_description || "",
                  specification: item.specification || "",
                  category: item.category || "",
                  quantity: String(item.quantity ?? 1),
                  unit: item.unit || "pcs",
                  unit_price: String(item.unit_price ?? 0),
                  notes: item.notes || "",
                }))
              : [blankItem()],
        });
      } catch (err) {
        if (active) {
          setError(err.message || t.failed);
        }
      } finally {
        if (active) setLoading(false);
      }
    }

    loadOrder();

    return () => {
      active = false;
    };
  }, [mode, order, companyId, orderId, t.failed]);

  function closePanel() {
    setMode("");
    setOrder(null);
    setReason("");
    setError("");
    setNotice("");
  }

  function updateField(name, value) {
    setForm((current) => ({
      ...current,
      [name]: value,
    }));
  }

  function updateItem(index, name, value) {
    setForm((current) => ({
      ...current,
      items: current.items.map((item, itemIndex) =>
        itemIndex === index
          ? { ...item, [name]: value }
          : item
      ),
    }));
  }

  async function submitEdit(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    if (reason.trim().length < 3) {
      setError(t.required);
      return;
    }

    const invalidItems =
      !form.items.length ||
      form.items.some(
        (item) =>
          item.item_description.trim().length < 2 ||
          !item.unit.trim() ||
          !Number.isFinite(Number(item.quantity)) ||
          Number(item.quantity) <= 0 ||
          !Number.isFinite(Number(item.unit_price)) ||
          Number(item.unit_price) < 0
      );

    if (invalidItems) {
      setError(t.noItems);
      return;
    }

    if (!String(form.supplier_id).trim()) {
      setError(t.failed);
      return;
    }

    setSaving(true);

    try {
      await updateManualPurchaseOrder(
        companyId,
        orderId,
        {
          ...form,
          supplier_id: form.supplier_id,
          tax_amount: Number(form.tax_amount || 0),
          discount_amount: Number(form.discount_amount || 0),
          items: form.items.map((item) => ({
            ...item,
            quantity: Number(item.quantity),
            unit_price: Number(item.unit_price),
          })),
        },
        reason
      );

      window.location.reload();
    } catch (err) {
      setError(err.message || t.failed);
    } finally {
      setSaving(false);
    }
  }

  async function submitCancel() {
    setError("");
    setNotice("");

    if (reason.trim().length < 3) {
      setError(t.required);
      return;
    }

    if (!window.confirm(t.confirm)) return;

    setSaving(true);

    try {
      if (source === "manual") {
        await cancelManualPurchaseOrder(
          companyId,
          orderId,
          reason
        );
      } else {
        await cancelPurchaseOrder(
          companyId,
          orderId,
          reason
        );
      }

      window.location.reload();
    } catch (err) {
      setError(err.message || t.failed);
    } finally {
      setSaving(false);
    }
  }

  const field = (label, name, type = "text") => (
    <label className="nova-po-action-field">
      <span>{label}</span>
      <input
        type={type}
        value={form[name]}
        onChange={(event) =>
          updateField(name, event.target.value)
        }
      />
    </label>
  );

  return (
    <section
      className="nova-po-actions"
      dir={rtl ? "rtl" : "ltr"}
    >
      <style>{`
        .nova-po-actions {
          display:flex;
          flex-wrap:wrap;
          gap:8px;
          margin-top:12px;
          color:inherit;
        }

        .nova-po-action-btn {
          display:inline-flex;
          align-items:center;
          gap:7px;
          border:1px solid var(--border-color,rgba(130,130,150,.3));
          border-radius:8px;
          padding:8px 11px;
          background:transparent;
          color:inherit;
          font:inherit;
          font-size:12px;
          cursor:pointer;
        }

        .nova-po-action-btn.primary {
          background:var(--accent-color,#6752d5);
          color:white;
          border-color:transparent;
        }

        .nova-po-action-btn.danger {
          color:#dc6262;
          border-color:rgba(220,90,90,.4);
        }

        .nova-po-action-btn:disabled {
          opacity:.55;
          cursor:not-allowed;
        }

        .nova-po-action-panel {
          flex-basis:100%;
          margin-top:8px;
          padding:14px;
          border:1px solid var(--border-color,rgba(130,130,150,.25));
          border-radius:10px;
          background:var(--card-bg,rgba(120,120,140,.04));
        }

        .nova-po-action-grid {
          display:grid;
          grid-template-columns:repeat(2,minmax(0,1fr));
          gap:10px;
        }

        .nova-po-action-field {
          display:flex;
          flex-direction:column;
          gap:5px;
          min-width:0;
          font-size:12px;
        }

        .nova-po-action-field span {
          font-weight:700;
          opacity:.8;
        }

        .nova-po-action-field input,
        .nova-po-action-field textarea {
          width:100%;
          box-sizing:border-box;
          padding:9px;
          border:1px solid var(--border-color,rgba(130,130,150,.3));
          border-radius:7px;
          background:var(--input-bg,transparent);
          color:inherit;
          font:inherit;
        }

        .nova-po-action-field textarea {
          min-height:70px;
          resize:vertical;
        }

        .nova-po-action-item {
          margin:12px 0;
          padding:11px;
          border:1px solid var(--border-color,rgba(130,130,150,.2));
          border-radius:8px;
        }

        .nova-po-action-item-head {
          display:flex;
          align-items:center;
          justify-content:space-between;
          gap:8px;
          margin-bottom:9px;
          font-size:12px;
          font-weight:750;
        }

        .nova-po-action-error {
          color:#df6666;
          font-size:12px;
          flex-basis:100%;
        }

        .nova-po-action-notice {
          color:#27a875;
          font-size:12px;
          flex-basis:100%;
        }

        @media(max-width:560px) {
          .nova-po-action-grid {
            grid-template-columns:1fr;
          }
        }
      `}</style>

      {canEdit && (
        <button
          type="button"
          className="nova-po-action-btn"
          onClick={() => {
            setMode("edit");
            setOrder(null);
            setReason("");
            setError("");
            setNotice("");
          }}
        >
          <Edit3 size={14} />
          {t.edit}
        </button>
      )}

      {canCancel && (
        <button
          type="button"
          className="nova-po-action-btn danger"
          onClick={() => {
            setMode("cancel");
            setReason("");
            setError("");
            setNotice("");
          }}
        >
          <Ban size={14} />
          {t.cancel}
        </button>
      )}

      {error && (
        <div className="nova-po-action-error" role="alert">
          {error}
        </div>
      )}

      {notice && (
        <div className="nova-po-action-notice" role="status">
          {notice}
        </div>
      )}

      {mode === "cancel" && (
        <div className="nova-po-action-panel">
          <label className="nova-po-action-field">
            <span>{t.cancelReason} *</span>
            <textarea
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              minLength={3}
              maxLength={2000}
              required
            />
          </label>

          <div style={{ display:"flex", gap:8, marginTop:10 }}>
            <button
              type="button"
              className="nova-po-action-btn"
              onClick={closePanel}
              disabled={saving}
            >
              <X size={14} />
              {t.close}
            </button>

            <button
              type="button"
              className="nova-po-action-btn danger"
              onClick={submitCancel}
              disabled={saving}
            >
              {saving ? (
                <Loader2 size={14} />
              ) : (
                <Ban size={14} />
              )}
              {t.cancel}
            </button>
          </div>
        </div>
      )}

      {mode === "edit" && (
        <form
          className="nova-po-action-panel"
          onSubmit={submitEdit}
        >
          {loading ? (
            <p>{t.loading}</p>
          ) : (
            <>
              <div className="nova-po-action-grid">
                {field(t.supplier, "supplier_id")}
                {field(t.currency, "currency")}
                {field(t.project, "project_name")}
                {field(t.cost, "cost_center")}
                {field(t.payment, "payment_terms")}
                {field(t.delivery, "delivery_terms")}
                {field(t.days, "delivery_days", "number")}
                {field(t.location, "delivery_location")}
                {field(t.tax, "tax_amount", "number")}
                {field(t.discount, "discount_amount", "number")}
              </div>

              {form.items.map((item, index) => (
                <div
                  className="nova-po-action-item"
                  key={index}
                >
                  <div className="nova-po-action-item-head">
                    <span>
                      {t.description} #{index + 1}
                    </span>

                    <button
                      type="button"
                      className="nova-po-action-btn danger"
                      onClick={() =>
                        setForm((current) => ({
                          ...current,
                          items: current.items.filter(
                            (_, i) => i !== index
                          ),
                        }))
                      }
                      disabled={form.items.length === 1}
                    >
                      <Trash2 size={13} />
                      {t.remove}
                    </button>
                  </div>

                  <div className="nova-po-action-grid">
                    {[
                      ["item_description", t.description],
                      ["specification", t.specification],
                      ["category", t.category],
                      ["quantity", t.quantity],
                      ["unit", t.unit],
                      ["unit_price", t.price],
                      ["notes", t.notes],
                    ].map(([name, label]) => (
                      <label
                        className="nova-po-action-field"
                        key={name}
                      >
                        <span>{label}</span>
                        <input
                          type={
                            name === "quantity" ||
                            name === "unit_price"
                              ? "number"
                              : "text"
                          }
                          min={
                            name === "quantity"
                              ? "0.0001"
                              : name === "unit_price"
                                ? "0"
                                : undefined
                          }
                          step={
                            name === "quantity" ||
                            name === "unit_price"
                              ? "0.0001"
                              : undefined
                          }
                          value={item[name] ?? ""}
                          onChange={(event) =>
                            updateItem(
                              index,
                              name,
                              event.target.value
                            )
                          }
                          required={
                            name === "item_description" ||
                            name === "quantity" ||
                            name === "unit"
                          }
                        />
                      </label>
                    ))}
                  </div>
                </div>
              ))}

              <button
                type="button"
                className="nova-po-action-btn"
                onClick={() =>
                  setForm((current) => ({
                    ...current,
                    items: [
                      ...current.items,
                      blankItem(),
                    ],
                  }))
                }
              >
                <Plus size={14} />
                {t.add}
              </button>

              <label
                className="nova-po-action-field"
                style={{ marginTop:12 }}
              >
                <span>{t.editReason} *</span>
                <textarea
                  value={reason}
                  onChange={(event) =>
                    setReason(event.target.value)
                  }
                  minLength={3}
                  maxLength={2000}
                  required
                />
              </label>

              <div style={{ display:"flex", gap:8, marginTop:12 }}>
                <button
                  type="button"
                  className="nova-po-action-btn"
                  onClick={closePanel}
                  disabled={saving}
                >
                  <X size={14} />
                  {t.close}
                </button>

                <button
                  type="submit"
                  className="nova-po-action-btn primary"
                  disabled={saving || loading}
                >
                  <Save size={14} />
                  {saving ? "…" : t.save}
                </button>
              </div>
            </>
          )}
        </form>
      )}
    </section>
  );
}
