
import { useEffect, useState } from "react";
import {
  ArrowUpFromLine,
  ArrowLeftRight,
  CheckCircle2,
  AlertCircle,
  PackagePlus,
} from "lucide-react";

import {
  issueInventoryStock,
  transferInventoryStock,
  createInventoryOpeningBalance,
  getInventoryReservations,
  createInventoryReservation,
  releaseInventoryReservation,
  fulfillInventoryReservation,
  getReturnableInventoryIssues,
  returnInventoryStock,
  getInventoryLots,
  getInventoryLotBalances,
  getInventorySerials,
} from "./services/inventory";

const labels = {
  ar: {
    fulfill: "تحويل الحجز إلى صرف", submitFulfill: "تأكيد الصرف من الحجز", successFulfill: "تم تحويل الحجز إلى حركة صرف بنجاح.",
    issue: "صرف مواد",
    opening: "الرصيد الافتتاحي",
    reserve: "حجز مخزون", release: "تحرير حجز", reservation: "الحجز النشط",
    submitReserve: "تأكيد الحجز", submitRelease: "تحرير الكمية",
    successReserve: "تم حجز الكمية بنجاح.", successRelease: "تم تحرير الكمية المحجوزة.",
    returns: "مرتجعات الصرف", selectIssue: "اختر حركة الصرف الأصلية", successReturn: "تم تسجيل المرتجع وربطه بحركة الصرف الأصلية.",
    submitOpening: "تسجيل الرصيد الافتتاحي",
    openingHelp: "يسجل مرة واحدة فقط قبل أول حركة للصنف في المستودع. يتطلب صلاحية مدير الشركة أو مدير المشتريات.",
    transfer: "تحويل بين المستودعات",
    warehouse: "المستودع", bin: "الموقع الداخلي", sourceBin: "موقع المصدر", destinationBin: "موقع الوجهة",
    source: "المستودع المصدر",
    destination: "المستودع المستلم",
    item: "الصنف",
    quantity: "الكمية", unitCost: "تكلفة الوحدة بالعملة الأساسية",
    trackingAllocation: "تخصيص الدُفعات (رقم الدفعة=الكمية، مفصولة بفواصل)",
    trackingSerials: "الأرقام التسلسلية (مفصولة بفواصل)",
    trackedReserveBlocked: "حجز الدُفعات والأرقام التسلسلية غير متاح بعد؛ لا يمكن حجز هذا الصنف حالياً.",
    reference: "المرجع",
    notes: "ملاحظات",
    submitIssue: "تأكيد الصرف",
    submitTransfer: "تأكيد التحويل",
    select: "اختر",
    successIssue: "تم صرف المواد وتحديث الرصيد.",
    successOpening: "تم تسجيل الرصيد الافتتاحي في سجل المخزون.",
    successTransfer: "تم التحويل وتحديث أرصدة المستودعين.",
    required: "يرجى إكمال الحقول المطلوبة.",
    different: "يجب اختيار مستودعين مختلفين.",
    saving: "جارٍ التنفيذ...",
  },
  fr: {
    fulfill: "Convertir la réservation en sortie", submitFulfill: "Confirmer la sortie réservée", successFulfill: "La réservation a été convertie en sortie de stock.",
    issue: "Sortie de stock",
    opening: "Stock initial",
    reserve: "Réserver du stock", release: "Libérer une réservation", reservation: "Réservation active",
    submitReserve: "Confirmer la réservation", submitRelease: "Libérer la quantité",
    successReserve: "Stock réservé avec succès.", successRelease: "Quantité réservée libérée.",
    returns: "Retours de sortie", selectIssue: "Choisir le mouvement de sortie d’origine", successReturn: "Retour enregistré et lié au mouvement de sortie d’origine.",
    submitOpening: "Enregistrer le stock initial",
    openingHelp: "À enregistrer une seule fois avant le premier mouvement de l’article dans l’entrepôt. Réservé à l’administrateur ou au responsable des achats.",
    transfer: "Transfert entre entrepôts",
    warehouse: "Entrepôt", bin: "Emplacement", sourceBin: "Emplacement source", destinationBin: "Emplacement destinataire",
    source: "Entrepôt source",
    destination: "Entrepôt destinataire",
    item: "Article",
    quantity: "Quantité", unitCost: "Coût unitaire en devise de base",
    trackingAllocation: "Lots (numéro=quantité, séparés par des virgules)",
    trackingSerials: "Numéros de série (séparés par des virgules)",
    trackedReserveBlocked: "La réservation des articles suivis par lot ou numéro de série n'est pas encore disponible.",
    reference: "Référence",
    notes: "Notes",
    submitIssue: "Confirmer la sortie",
    submitTransfer: "Confirmer le transfert",
    select: "Sélectionner",
    successIssue: "Sortie enregistrée et stock mis à jour.",
    successOpening: "Le stock initial a été enregistré dans le registre.",
    successTransfer: "Transfert enregistré et stocks mis à jour.",
    required: "Veuillez remplir les champs obligatoires.",
    different: "Les deux entrepôts doivent être différents.",
    saving: "Traitement...",
  },
  en: {
    fulfill: "Fulfill reservation", submitFulfill: "Issue reserved stock", successFulfill: "Reserved stock was issued successfully.",
    issue: "Stock issue",
    opening: "Opening balance",
    reserve: "Reserve stock", release: "Release reservation", reservation: "Active reservation",
    submitReserve: "Confirm reservation", submitRelease: "Release quantity",
    successReserve: "Stock reserved successfully.", successRelease: "Reserved quantity released.",
    returns: "Issue returns", selectIssue: "Select the original issue movement", successReturn: "Return recorded and linked to the original issue.",
    submitOpening: "Post opening balance",
    openingHelp: "Recorded once, before the first stock movement for this item in this warehouse. Requires company administrator or procurement manager permission.",
    transfer: "Warehouse transfer",
    warehouse: "Warehouse", bin: "Bin / location", sourceBin: "Source bin", destinationBin: "Destination bin",
    source: "Source warehouse",
    destination: "Destination warehouse",
    item: "Item",
    quantity: "Quantity", unitCost: "Unit cost in company base currency",
    trackingAllocation: "Lot allocations (lot number=quantity, comma-separated)",
    trackingSerials: "Serial numbers (comma-separated)",
    trackedReserveBlocked: "Reservations for lot- or serial-tracked items are not available yet.",
    reference: "Reference",
    notes: "Notes",
    submitIssue: "Confirm issue",
    submitTransfer: "Confirm transfer",
    select: "Select",
    successIssue: "Stock issue posted and balance updated.",
    successOpening: "Opening balance posted to the stock ledger.",
    successTransfer: "Transfer posted and both balances updated.",
    required: "Please complete the required fields.",
    different: "Select two different warehouses.",
    saving: "Processing...",
  },
};

const initialForm = {
  warehouse_id: "",
  bin_id: "",
  source_warehouse_id: "",
  source_bin_id: "",
  destination_warehouse_id: "",
  destination_bin_id: "",
  item_id: "",
  quantity: "",
  unit_cost: "0",
  tracking_values: "",
  reference: "",
  notes: "",
};

const operationStyles = `
.nova-inventory .operation-switch {
  display:flex;
  gap:7px;
  flex-wrap:wrap;
  margin:12px 0;
}
.nova-inventory .operation-switch button {
  min-height:32px;
  border:1px solid var(--border-color, rgba(130,130,150,.25));
  border-radius:8px;
  padding:6px 10px;
  background:var(--card-bg, rgba(120,120,140,.08));
  color:inherit;
  cursor:pointer;
  display:inline-flex;
  align-items:center;
  justify-content:center;
  gap:6px;
  font:inherit;
  font-size:11px;
  font-weight:600;
}
.nova-inventory .operation-switch button.active {
  background:#6752d5;
  border-color:#6752d5;
  color:white;
}
.nova-inventory .operation-form {
  display:grid;
  grid-template-columns:repeat(2,minmax(0,1fr));
  gap:10px;
}
.nova-inventory .operation-field {
  display:flex;
  flex-direction:column;
  gap:5px;
  min-width:0;
}
.nova-inventory .operation-field.full {
  grid-column:1/-1;
}
.nova-inventory .operation-field label {
  font-size:11px;
  font-weight:700;
}
.nova-inventory .operation-field input,
.nova-inventory .operation-field select,
.nova-inventory .operation-field textarea {
  width:100%;
  min-height:34px;
  padding:7px 9px;
  border:1px solid var(--border-color, rgba(130,130,150,.3));
  border-radius:7px;
  background:var(--input-bg, transparent);
  color:inherit;
  font:inherit;
  font-size:11px;
}
.nova-inventory .operation-field textarea {
  min-height:65px;
  resize:vertical;
}
.nova-inventory .operation-submit {
  min-height:32px;
  margin-top:12px;
  border:1px solid #6752d5;
  border-radius:8px;
  padding:6px 12px;
  background:#6752d5;
  color:white;
  font:inherit;
  font-size:11px;
  font-weight:600;
  cursor:pointer;
}
.nova-inventory .operation-submit:disabled {
  opacity:.55;
  cursor:not-allowed;
}
@media(max-width:650px) {
  .nova-inventory .operation-form {
    grid-template-columns:1fr;
  }
  .nova-inventory .operation-field.full {
    grid-column:auto;
  }
  .nova-inventory .operation-switch button {
    flex:1 1 42%;
  }
}
`;

export default function InventoryOperations({
  company,
  warehouses = [],
  bins = [],
  items = [],
  language = "ar",
  onSuccess,
}) {
  const t = labels[language] || labels.ar;
  const rtl = language === "ar";

  const [mode, setMode] = useState("issue");
  const [form, setForm] = useState(initialForm);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [reservations, setReservations] = useState([]);
  const [selectedReservationId, setSelectedReservationId] = useState("");
  const [returnableIssues, setReturnableIssues] = useState([]);
  const [selectedIssueId, setSelectedIssueId] = useState("");
  const [trackingLots, setTrackingLots] = useState([]);
  const [trackingSerials, setTrackingSerials] = useState([]);

  function update(field, value) {
    setForm((current) => ({
      ...current,
      [field]: value,
      ...(field === "warehouse_id" ? { bin_id: "" } : {}),
      ...(field === "source_warehouse_id" ? { source_bin_id: "" } : {}),
      ...(field === "destination_warehouse_id" ? { destination_bin_id: "" } : {}),
    }));
  }

  async function loadReservations() {
    try {
      const rows = await getInventoryReservations(company.id);
      setReservations(Array.isArray(rows) ? rows : []);
    } catch (err) {
      setError(err.message || "Unable to load reservations");
    }
  }

  async function loadReturnableIssues() {
    try {
      const rows = await getReturnableInventoryIssues(company.id);
      setReturnableIssues(Array.isArray(rows) ? rows : []);
    } catch (err) {
      setError(err.message || "Unable to load returnable issues");
    }
  }

  useEffect(() => {
    loadReservations();
    loadReturnableIssues();
  }, [company.id]);

  const selectedReturnIssue = returnableIssues.find((row) => row.issue_movement_id === selectedIssueId);
  const selectedTrackingItem = mode === "return"
    ? items.find((row) => row.id === selectedReturnIssue?.item_id)
    : items.find((row) => row.id === form.item_id);
  const trackingMode = selectedTrackingItem?.tracking_mode || "none";

  useEffect(() => {
    const itemId = mode === "return" ? selectedReturnIssue?.item_id : form.item_id;
    const warehouseId = mode === "transfer" ? form.source_warehouse_id : form.warehouse_id;
    const binId = mode === "transfer" ? form.source_bin_id : form.bin_id;
    const effectiveBinId = binId || bins.find((bin) => bin.warehouse_id === warehouseId && bin.is_default)?.id || "";
    if (!itemId) {
      setTrackingLots([]);
      setTrackingSerials([]);
      return;
    }
    if (mode === "return") {
      getInventoryLots(company.id, itemId)
        .then((rows) => setTrackingLots(Array.isArray(rows) ? rows : []))
        .catch(() => setTrackingLots([]));
    } else {
      const lotWarehouse = mode === "opening" ? "" : warehouseId;
      getInventoryLotBalances(company.id, lotWarehouse, itemId, false)
        .then((rows) => setTrackingLots((Array.isArray(rows) ? rows : []).filter((row) => !effectiveBinId || row.bin_id === effectiveBinId)))
        .catch(() => setTrackingLots([]));
    }
    getInventorySerials(company.id, itemId, mode === "return" ? "" : warehouseId, mode === "return" ? "issued" : "")
      .then((rows) => setTrackingSerials(Array.isArray(rows) ? rows.filter((row) =>
        mode === "return"
          ? row.status === "issued"
          : ["in_stock", "returned"].includes(row.status) && (!effectiveBinId || row.current_bin_id === effectiveBinId)
      ) : []))
      .catch(() => setTrackingSerials([]));
  }, [company.id, form.item_id, form.warehouse_id, form.bin_id, form.source_warehouse_id, form.source_bin_id, mode, selectedIssueId, returnableIssues, items]);

  function resetMessages() {
    setError("");
    setNotice("");
  }

  async function submit(event) {
    event.preventDefault();
    resetMessages();

    if (mode === "release" || mode === "fulfill") {
      if (!selectedReservationId || (mode === "fulfill" && !form.reference.trim())) {
        setError(t.required);
        return;
      }
    } else if (mode === "return") {
      if (!selectedIssueId || !form.warehouse_id || !form.quantity ||
          Number(form.quantity) <= 0 || !form.reference.trim()) {
        setError(t.required);
        return;
      }
    } else {
      if (!form.item_id || !form.quantity || Number(form.quantity) <= 0 ||
          (mode === "opening" && (!Number.isFinite(Number(form.unit_cost)) || Number(form.unit_cost) < 0))) {
        setError(t.required);
        return;
      }
      if (mode !== "transfer" && !form.warehouse_id) {
        setError(t.required);
        return;
      }
      if ((mode === "opening" || mode === "reserve") && !form.reference.trim()) {
        setError(t.required);
        return;
      }
    }

    if (
      mode === "transfer" &&
      (!form.source_warehouse_id || !form.destination_warehouse_id)
    ) {
      setError(t.required);
      return;
    }

    if (
      mode === "transfer" &&
      form.source_warehouse_id === form.destination_warehouse_id
    ) {
      setError(t.different);
      return;
    }

    setSaving(true);

    try {
      const common = {
        item_id: form.item_id,
        quantity: Number(form.quantity),
        reference: form.reference.trim() || null,
        notes: form.notes.trim() || null,
      };

      const trackingParts = form.tracking_values.split(",").map((value) => value.trim()).filter(Boolean);
      let trackingPayload = {};
      if (trackingMode === "lot") {
        const parts = trackingParts.map((entry) => {
          const separator = entry.lastIndexOf("=");
          if (separator <= 0) throw new Error(t.trackingAllocation);
          return { number: entry.slice(0, separator).trim(), quantity: Number(entry.slice(separator + 1).trim()) };
        });
        if (parts.some((part) => !part.number || !Number.isFinite(part.quantity) || part.quantity <= 0)) throw new Error(t.trackingAllocation);
        if (mode === "opening") {
          trackingPayload.lot_allocations = parts.map((part) => ({ lot_number: part.number, quantity: part.quantity }));
        } else {
          trackingPayload.lot_allocations = parts.map((part) => {
            const lot = trackingLots.find((row) => row.lot_number.toLowerCase() === part.number.toLowerCase());
            if (!lot) throw new Error(`Lot not found at the selected location: ${part.number}`);
            return { lot_id: lot.lot_id || lot.id, quantity: part.quantity };
          });
        }
      } else if (trackingMode === "serial") {
        if (mode === "opening") {
          trackingPayload.serial_numbers = trackingParts;
        } else {
          trackingPayload.serial_ids = trackingParts.map((number) => {
            const serial = trackingSerials.find((row) => row.serial_number.toLowerCase() === number.toLowerCase());
            if (!serial) throw new Error(`Serial number not available: ${number}`);
            return serial.id;
          });
        }
      } else if (trackingParts.length) {
        throw new Error("This item does not use lot or serial tracking.");
      }

      if (mode === "issue") {
        await issueInventoryStock(company.id, {
          ...common,
          warehouse_id: form.warehouse_id,
          bin_id: form.bin_id || null,
          ...trackingPayload,
        });

        setNotice(t.successIssue);
      } else if (mode === "transfer") {
        await transferInventoryStock(company.id, {
          ...common,
          source_warehouse_id: form.source_warehouse_id,
          source_bin_id: form.source_bin_id || null,
          destination_warehouse_id: form.destination_warehouse_id,
          destination_bin_id: form.destination_bin_id || null,
          ...trackingPayload,
        });

        setNotice(t.successTransfer);
      } else if (mode === "opening") {
        await createInventoryOpeningBalance(company.id, {
          ...common,
          warehouse_id: form.warehouse_id,
          bin_id: form.bin_id || null,
          reference: form.reference.trim(),
          unit_cost: Number(form.unit_cost),
          ...trackingPayload,
        });
        setNotice(t.successOpening);
      } else if (mode === "reserve") {
        await createInventoryReservation(company.id, {
          ...common,
          warehouse_id: form.warehouse_id,
          bin_id: form.bin_id || null,
          reference: form.reference.trim(),
          ...trackingPayload,
        });
        setNotice(t.successReserve);
      } else if (mode === "return") {
        await returnInventoryStock(company.id, {
          issue_movement_id: selectedIssueId,
          warehouse_id: form.warehouse_id,
          bin_id: form.bin_id || null,
          quantity: Number(form.quantity),
          reference: form.reference.trim(),
          notes: form.notes.trim() || null,
          ...trackingPayload,
        });
        setNotice(t.successReturn);
      } else if (mode === "fulfill") {
        await fulfillInventoryReservation(company.id, selectedReservationId, {
          reference: form.reference.trim(),
          notes: form.notes.trim() || null,
        });
        setNotice(t.successFulfill);
      } else {
        const payload = { notes: form.notes.trim() || null };
        await releaseInventoryReservation(company.id, selectedReservationId, payload);
        setNotice(t.successRelease);
      }

      setForm(initialForm);
      if (mode === "reserve" || mode === "release" || mode === "fulfill") {
        await loadReservations();
        setSelectedReservationId("");
      }
      if (mode === "return" || mode === "issue") {
        await loadReturnableIssues();
        setSelectedIssueId("");
      }

      if (onSuccess) {
        await onSuccess();
      }
    } catch (err) {
      setError(err.message || "Operation failed");
    } finally {
      setSaving(false);
    }
  }

  const availableItems = items.filter(
    (item) => item.is_active !== false
  );

  return (
    <section
      className="nova-inventory"
      dir={rtl ? "rtl" : "ltr"}
    >
      <style>{operationStyles}</style>

      <div className="inv-panel">
        <div className="inv-head">
          <h2>{mode === "issue" ? t.issue : mode === "transfer" ? t.transfer : mode === "opening" ? t.opening : mode === "reserve" ? t.reserve : mode === "return" ? t.returns : mode === "fulfill" ? t.fulfill : t.release}</h2>
        </div>

        <div className="operation-switch">
          <button
            type="button"
            className={mode === "issue" ? "active" : ""}
            onClick={() => {
              setMode("issue");
              resetMessages();
            }}
          >
            <ArrowUpFromLine size={14} />
            {t.issue}
          </button>

          <button
            type="button"
            className={mode === "transfer" ? "active" : ""}
            onClick={() => {
              setMode("transfer");
              resetMessages();
            }}
          >
            <ArrowLeftRight size={14} />
            {t.transfer}
          </button>
          <button
            type="button"
            className={mode === "opening" ? "active" : ""}
            onClick={() => {
              setMode("opening");
              resetMessages();
            }}
          >
            <PackagePlus size={14} />
            {t.opening}
          </button>
          <button type="button" className={mode === "reserve" ? "active" : ""} onClick={() => { setMode("reserve"); resetMessages(); }}>
            {t.reserve}
          </button>
          <button type="button" className={mode === "release" ? "active" : ""} onClick={() => { setMode("release"); resetMessages(); }}>
            {t.release}
          </button>
          <button type="button" className={mode === "fulfill" ? "active" : ""} onClick={() => { setMode("fulfill"); resetMessages(); }}>
            {t.fulfill}
          </button>
          <button type="button" className={mode === "return" ? "active" : ""} onClick={() => { setMode("return"); resetMessages(); }}>
            {t.returns}
          </button>

        </div>

        {error && (
          <div className="inv-alert">
            <AlertCircle size={14} />
            {error}
          </div>
        )}

        {notice && (
          <div className="inv-alert inv-success">
            <CheckCircle2 size={14} />
            {notice}
          </div>
        )}

        {mode === "opening" && (
          <div className="inv-alert" style={{ background: "rgba(103,82,213,.10)", color: "inherit" }}>
            {t.openingHelp}
          </div>
        )}

        <form onSubmit={submit}>
          <div className="operation-form">
            {(mode === "release" || mode === "fulfill") && <div className="operation-field full">
              <label>{t.reservation}</label>
              <select required value={selectedReservationId} onChange={(e) => setSelectedReservationId(e.target.value)}>
                <option value="">{t.select}</option>
                {reservations.map((reservation) => <option key={reservation.id} value={reservation.id}>
                  {reservation.sku} — {reservation.item_name} · {reservation.warehouse_name} · {bins.find((bin) => bin.id === reservation.bin_id)?.bin_code || ""} · {reservation.remaining_quantity} {reservation.unit} · {reservation.reference}
                </option>)}
              </select>
            </div>}
            {mode === "return" && <div className="operation-field full">
              <label>{t.selectIssue}</label>
              <select required value={selectedIssueId} onChange={(e) => setSelectedIssueId(e.target.value)}>
                <option value="">{t.select}</option>
                {returnableIssues.map((issue) => <option key={issue.issue_movement_id} value={issue.issue_movement_id}>
                  {issue.sku} — {issue.item_name} · {issue.original_warehouse_name} · {bins.find((bin) => bin.id === issue.original_bin_id)?.bin_code || ""} · {issue.remaining_quantity} {issue.unit} · {issue.issue_reference} · {new Date(issue.issued_at).toLocaleDateString()}
                </option>)}
              </select>
            </div>}
            {mode !== "release" && mode !== "fulfill" && (mode !== "transfer" ? (
              <div className="operation-field">
                <label>{t.warehouse}</label>
                <select
                  required
                  value={form.warehouse_id}
                  onChange={(e) =>
                    update("warehouse_id", e.target.value)
                  }
                >
                  <option value="">{t.select}</option>
                  {warehouses.map((warehouse) => (
                    <option
                      key={warehouse.id}
                      value={warehouse.id}
                    >
                      {warehouse.name}
                    </option>
                  ))}
                </select>
              </div>
            ) : (
              <>
                <div className="operation-field">
                  <label>{t.source}</label>
                  <select
                    required
                    value={form.source_warehouse_id}
                    onChange={(e) =>
                      update("source_warehouse_id", e.target.value)
                    }
                  >
                    <option value="">{t.select}</option>
                    {warehouses.map((warehouse) => (
                      <option
                        key={warehouse.id}
                        value={warehouse.id}
                      >
                        {warehouse.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="operation-field">
                  <label>{t.destination}</label>
                  <select
                    required
                    value={form.destination_warehouse_id}
                    onChange={(e) =>
                      update("destination_warehouse_id", e.target.value)
                    }
                  >
                    <option value="">{t.select}</option>
                    {warehouses.map((warehouse) => (
                      <option
                        key={warehouse.id}
                        value={warehouse.id}
                      >
                        {warehouse.name}
                      </option>
                    ))}
                  </select>
                </div>
              </>
            ))}

            {mode !== "transfer" && mode !== "release" && mode !== "fulfill" && (
              <div className="operation-field">
                <label>{t.bin}</label>
                <select value={form.bin_id} onChange={(e) => update("bin_id", e.target.value)}>
                  <option value="">{t.select}</option>
                  {bins.filter((bin) => bin.warehouse_id === form.warehouse_id).map((bin) => (
                    <option key={bin.id} value={bin.id}>{bin.bin_code} — {bin.name}{bin.is_default ? " ★" : ""}</option>
                  ))}
                </select>
              </div>
            )}
            {mode === "transfer" && (
              <>
                <div className="operation-field">
                  <label>{t.sourceBin}</label>
                  <select value={form.source_bin_id} onChange={(e) => update("source_bin_id", e.target.value)}>
                    <option value="">{t.select}</option>
                    {bins.filter((bin) => bin.warehouse_id === form.source_warehouse_id).map((bin) => (
                      <option key={bin.id} value={bin.id}>{bin.bin_code} — {bin.name}{bin.is_default ? " ★" : ""}</option>
                    ))}
                  </select>
                </div>
                <div className="operation-field">
                  <label>{t.destinationBin}</label>
                  <select value={form.destination_bin_id} onChange={(e) => update("destination_bin_id", e.target.value)}>
                    <option value="">{t.select}</option>
                    {bins.filter((bin) => bin.warehouse_id === form.destination_warehouse_id).map((bin) => (
                      <option key={bin.id} value={bin.id}>{bin.bin_code} — {bin.name}{bin.is_default ? " ★" : ""}</option>
                    ))}
                  </select>
                </div>
              </>
            )}
            {mode !== "release" && mode !== "fulfill" && mode !== "return" && <div className="operation-field">
              <label>{t.item}</label>
              <select
                required
                value={form.item_id}
                onChange={(e) =>
                  update("item_id", e.target.value)
                }
              >
                <option value="">{t.select}</option>
                {availableItems.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.sku} — {item.name} ({item.unit})
                  </option>
                ))}
              </select>
            </div>}

            {trackingMode === "lot" && mode !== "release" && mode !== "fulfill" && (
              <div className="operation-field full">
                <label>{t.trackingAllocation}</label>
                <input
                  value={form.tracking_values}
                  placeholder="LOT-001=5, LOT-002=3"
                  onChange={(e) => update("tracking_values", e.target.value)}
                />
                {mode !== "opening" && trackingLots.length > 0 && (
                  <small>{trackingLots.map((lot) => `${lot.lot_number}: ${lot.quantity}`).join(" · ")}</small>
                )}
              </div>
            )}
            {trackingMode === "serial" && mode !== "release" && mode !== "fulfill" && (
              <div className="operation-field full">
                <label>{t.trackingSerials}</label>
                <input
                  value={form.tracking_values}
                  placeholder="SN-001, SN-002"
                  onChange={(e) => update("tracking_values", e.target.value)}
                />
                {trackingSerials.length > 0 && (
                  <small>{trackingSerials.map((serial) => serial.serial_number).join(" · ")}</small>
                )}
              </div>
            )}
            {mode === "opening" && <div className="operation-field">
              <label>{t.unitCost}</label>
              <input
                required
                type="number"
                min="0"
                step="0.0001"
                value={form.unit_cost}
                onChange={(e) => update("unit_cost", e.target.value)}
              />
            </div>}
            {mode !== "release" && mode !== "fulfill" && <div className="operation-field">
              <label>{t.quantity}</label>
              <input
                required
                type="number"
                min="0.0001"
                max={mode === "return" ? (returnableIssues.find((issue) => issue.issue_movement_id === selectedIssueId)?.remaining_quantity || undefined) : undefined}
                step="0.0001"
                value={form.quantity}
                onChange={(e) =>
                  update("quantity", e.target.value)
                }
              />
            </div>}

            {mode !== "release" && <div className="operation-field">
              <label>{t.reference}</label>
              <input
                value={form.reference}
                onChange={(e) =>
                  update("reference", e.target.value)
                }
              />
            </div>}

            <div className="operation-field full">
              <label>{t.notes}</label>
              <textarea
                value={form.notes}
                onChange={(e) =>
                  update("notes", e.target.value)
                }
              />
            </div>
          </div>

          <button
            className="operation-submit"
            disabled={
              saving ||
              (mode !== "release" && mode !== "fulfill" && warehouses.length === 0) ||
              ((mode === "issue" || mode === "transfer" || mode === "opening" || mode === "reserve") && availableItems.length === 0) ||
              ((mode === "release" || mode === "fulfill") && reservations.length === 0) ||
              (mode === "return" && returnableIssues.length === 0)
            }
          >
            {saving
              ? t.saving
              : mode === "issue"
                ? t.submitIssue
                : mode === "transfer"
                  ? t.submitTransfer
                  : mode === "opening"
                    ? t.submitOpening
                    : mode === "reserve"
                      ? t.submitReserve
                      : mode === "return"
                        ? t.returns
                        : mode === "fulfill"
                          ? t.submitFulfill
                          : t.submitRelease}
          </button>
        </form>
      </div>
    </section>
  );
}
