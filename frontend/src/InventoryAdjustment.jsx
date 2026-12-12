
import { useEffect, useMemo, useState } from "react";
import {
  ClipboardCheck,
  AlertCircle,
  CheckCircle2,
} from "lucide-react";
import {
  createInventoryAdjustment,
  getInventoryBalances,
  getInventoryLots,
  getInventoryLotBalances,
  getInventorySerials,
} from "./services/inventory";

const copy = {
  ar: {
    title: "الجرد الفعلي وتسوية المخزون",
    warehouse: "المستودع",
    item: "الصنف",
    select: "اختر",
    system: "الرصيد في النظام",
    counted: "الكمية الفعلية بعد الجرد",
    unitCost: "تكلفة الوحدة للزيادة بالعملة الأساسية",
    reason: "سبب التسوية",
    reference: "المرجع (إلزامي)",
    submit: "اعتماد نتيجة الجرد",
    saving: "جارٍ تسجيل التسوية...",
    required: "يرجى إكمال الحقول المطلوبة.",
    success: "تم تسجيل نتيجة الجرد وتحديث رصيد المخزون.",
    noData: "أنشئ مستودعاً وصنفاً أولاً.",
    balanceLoading: "جارٍ تحميل الرصيد...",
    balanceError: "تعذر تحميل رصيد المستودع. يرجى إعادة اختيار المستودع.",
    trackedBlocked: "يجب إدخال رقم تسلسلي فريد لكل وحدة تم العثور عليها فعلياً. الأرقام المحجوزة لا يمكن تسجيلها كمفقودة.",
    serialCounts: "الأرقام التسلسلية الموجودة فعلياً (رقم واحد في كل سطر)",
    serialHelp: "يمكن إدخال أرقام مسجلة أو أرقام جديدة تم العثور عليها. الأرقام المسجلة في مستودع آخر أو الصادرة لا يمكن نقلها بالجرد.",
    lotCounts: "الكمية الفعلية لكل دفعة (رقم الدفعة | الكمية)",
    lotHelp: "أدخل كل دفعة في سطر مستقل. يجب أن يتطابق مجموع كميات الدفعات مع إجمالي الكمية الفعلية.",
  },
  fr: {
    title: "Inventaire physique et ajustement",
    warehouse: "Entrepôt",
    item: "Article",
    select: "Sélectionner",
    system: "Stock dans le système",
    counted: "Quantité physique comptée",
    unitCost: "Coût unitaire pour l’ajustement positif (devise de base)",
    reason: "Motif de l'ajustement",
    reference: "Référence (obligatoire)",
    submit: "Valider le comptage",
    saving: "Enregistrement...",
    required: "Veuillez remplir les champs obligatoires.",
    success: "Comptage enregistré et stock mis à jour.",
    noData: "Créez d'abord un entrepôt et un article.",
    balanceLoading: "Chargement du stock...",
    balanceError: "Impossible de charger le stock. Veuillez sélectionner à nouveau l'entrepôt.",
    trackedBlocked: "Saisissez un numéro de série unique pour chaque unité physiquement présente. Les numéros réservés ne peuvent pas être déclarés manquants.",
    serialCounts: "Numéros de série physiquement présents (un par ligne)",
    serialHelp: "Vous pouvez saisir des numéros enregistrés ou de nouveaux numéros trouvés. Les numéros situés dans un autre entrepôt ou déjà sortis ne peuvent pas être déplacés par inventaire.",
    lotCounts: "Quantité physique par lot (numéro | quantité)",
    lotHelp: "Saisissez un lot par ligne. La somme doit correspondre à la quantité physique totale.",
  },
  en: {
    title: "Physical stock count and adjustment",
    warehouse: "Warehouse",
    item: "Item",
    select: "Select",
    system: "System balance",
    counted: "Physical counted quantity",
    unitCost: "Unit cost for positive adjustment (base currency)",
    reason: "Adjustment reason",
    reference: "Reference (required)",
    submit: "Post stock count",
    saving: "Posting adjustment...",
    required: "Please complete the required fields.",
    success: "Physical count posted and stock balance updated.",
    noData: "Create a warehouse and an item first.",
    balanceLoading: "Loading warehouse balance...",
    balanceError: "Unable to load the warehouse balance. Please select the warehouse again.",
    trackedBlocked: "Enter one unique serial number for every unit physically found. Reserved serials cannot be marked missing.",
    serialCounts: "Serial numbers physically present (one per line)",
    serialHelp: "Enter registered serials or newly discovered serials. Serials assigned to another warehouse or already issued cannot be moved through a stock count.",
    lotCounts: "Physical quantity per lot (lot number | quantity)",
    lotHelp: "Enter one lot per line. The sum must equal the total physical count.",
  },
};

const adjustmentStyles = `
.nova-inventory-adjustment .inv-head h2 {
  font-size:14px;
  font-weight:700;
}
.nova-inventory-adjustment .inv-head h2 svg {
  width:15px;
  height:15px;
}
.nova-inventory-adjustment .inv-form {
  display:grid;
  grid-template-columns:repeat(2,minmax(0,1fr));
  gap:10px;
}
.nova-inventory-adjustment .inv-field {
  display:flex;
  flex-direction:column;
  gap:5px;
  min-width:0;
}
.nova-inventory-adjustment .inv-field.full {
  grid-column:1/-1;
}
.nova-inventory-adjustment .inv-field label {
  font-size:11px;
  font-weight:700;
}
.nova-inventory-adjustment .inv-field input,
.nova-inventory-adjustment .inv-field select,
.nova-inventory-adjustment .inv-field textarea {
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
.nova-inventory-adjustment .inv-field textarea {
  min-height:65px;
  resize:vertical;
}
.nova-inventory-adjustment .inv-field input[readonly] {
  opacity:.8;
  cursor:default;
}
.nova-inventory-adjustment .inv-actions {
  margin-top:12px;
}
.nova-inventory-adjustment .inv-actions .inv-btn {
  min-height:32px;
  padding:6px 12px;
  font-size:11px;
}
.nova-inventory-adjustment .inv-balance-status {
  font-size:10px;
  opacity:.7;
  margin-top:3px;
}
@media(max-width:650px) {
  .nova-inventory-adjustment .inv-form {
    grid-template-columns:1fr;
  }
  .nova-inventory-adjustment .inv-form .inv-field.full {
    grid-column:auto;
  }
}
`;

export default function InventoryAdjustment({
  company,
  warehouses = [],
  bins = [],
  items = [],
  language = "ar",
  onSuccess,
}) {
  const t = copy[language] || copy.ar;
  const rtl = language === "ar";

  const [warehouseId, setWarehouseId] = useState("");
  const [binId, setBinId] = useState("");
  const [itemId, setItemId] = useState("");
  const [counted, setCounted] = useState("");
  const [unitCost, setUnitCost] = useState("");
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [warehouseBalances, setWarehouseBalances] = useState([]);
  const [balanceLoading, setBalanceLoading] = useState(false);
  const [balanceError, setBalanceError] = useState("");
  const [trackedLots, setTrackedLots] = useState([]);
  const [lotCountsText, setLotCountsText] = useState("");
  const [serialCountsText, setSerialCountsText] = useState("");
  const [trackedSerials, setTrackedSerials] = useState([]);

  useEffect(() => {
    let active = true;

    setWarehouseBalances([]);
    setBalanceError("");

    if (!warehouseId) {
      setBalanceLoading(false);
      return () => {
        active = false;
      };
    }

    async function loadWarehouseBalance() {
      setBalanceLoading(true);

      try {
        const result = await getInventoryBalances(
          company.id,
          warehouseId
        );

        if (active) {
          setWarehouseBalances(
            Array.isArray(result) ? result : []
          );
        }
      } catch {
        if (active) {
          setWarehouseBalances([]);
          setBalanceError(t.balanceError);
        }
      } finally {
        if (active) {
          setBalanceLoading(false);
        }
      }
    }

    loadWarehouseBalance();

    return () => {
      active = false;
    };
  }, [company.id, warehouseId, t.balanceError]);

  const selectedBalance = useMemo(
    () => {
      const selectedBin = binId || bins.find((bin) => bin.warehouse_id === warehouseId && bin.is_default)?.id;
      return warehouseBalances.find((row) =>
        String(row.warehouse_id) === String(warehouseId) &&
        String(row.item_id) === String(itemId) &&
        (!selectedBin || String(row.bin_id) === String(selectedBin))
      );
    },
    [warehouseBalances, warehouseId, itemId, binId, bins]
  );

  const selectedItem = items.find(
    (item) => String(item.id) === String(itemId)
  );

  useEffect(() => {
    let active = true;
    setTrackedSerials([]);
    if (!selectedItem || selectedItem.tracking_mode !== "serial" || !warehouseId) return () => { active = false; };
    getInventorySerials(company.id, itemId, warehouseId, "")
      .then((rows) => {
        if (!active) return;
        const effectiveBin = binId || bins.find((bin) => bin.warehouse_id === warehouseId && bin.is_default)?.id || "";
        setTrackedSerials((Array.isArray(rows) ? rows : []).filter((row) =>
          row.current_bin_id === effectiveBin && ["in_stock", "returned", "reserved"].includes(row.status)
        ));
      })
      .catch(() => { if (active) setTrackedSerials([]); });
    return () => { active = false; };
  }, [company.id, warehouseId, binId, itemId, selectedItem?.tracking_mode, bins]);

  useEffect(() => {
    let active = true;
    setTrackedLots([]);
    if (!selectedItem || selectedItem.tracking_mode !== "lot" || !warehouseId) return () => { active = false; };
    const effectiveBin = binId || bins.find((bin) => bin.warehouse_id === warehouseId && bin.is_default)?.id || "";
    Promise.all([
      getInventoryLots(company.id, itemId),
      getInventoryLotBalances(company.id, { warehouse_id: warehouseId, item_id: itemId }),
    ]).then(([masters, balances]) => {
      if (!active) return;
      const rows = Array.isArray(masters) ? masters : [];
      const balanceRows = Array.isArray(balances) ? balances : [];
      setTrackedLots(rows.map((lot) => {
        const matching = balanceRows.filter((row) => row.lot_id === lot.id && (!effectiveBin || row.bin_id === effectiveBin));
        return { lot_id: lot.id, lot_number: lot.lot_number, quantity: matching.reduce((sum, row) => sum + Number(row.quantity || 0), 0) };
      }));
    }).catch(() => { if (active) setTrackedLots([]); });
    return () => { active = false; };
  }, [company.id, warehouseId, binId, itemId, selectedItem?.tracking_mode, bins]);

  async function submit(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    if (
      !warehouseId ||
      !itemId ||
      counted === "" ||
      !Number.isFinite(Number(counted)) ||
      Number(counted) < 0 ||
      reason.trim().length < 3
    ) {
      setError(t.required);
      return;
    }

    let trackingPayload = {};
    if (selectedItem?.tracking_mode === "serial") {
      const serialNumbers = String(serialCountsText || "").split(/[\r\n,;]+/).map((value) => value.trim().toUpperCase()).filter(Boolean);
      if (
        Number(counted) !== Math.floor(Number(counted))
        || serialNumbers.length !== Number(counted)
        || new Set(serialNumbers).size !== serialNumbers.length
      ) {
        setError(t.trackedBlocked);
        return;
      }
      trackingPayload.serial_numbers = serialNumbers;
    }
    if (selectedItem?.tracking_mode === "lot") {
      const rows = String(lotCountsText || "").split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
      const parsed = rows.map((line) => {
        const parts = line.split("|").map((part) => part.trim());
        if (parts.length !== 2 || !parts[0] || !Number.isFinite(Number(parts[1])) || Number(parts[1]) < 0) return null;
        const lot = trackedLots.find((entry) => entry.lot_number.toLowerCase() === parts[0].toLowerCase());
        return lot ? { lot_id: lot.lot_id, counted_quantity: Number(parts[1]) } : null;
      });
      if (!parsed.length || parsed.some((row) => !row)) {
        setError(t.lotHelp);
        return;
      }
      trackingPayload.lot_counts = parsed;
    }

    if (balanceLoading || balanceError) {
      setError(balanceError || t.balanceLoading);
      return;
    }

    setSaving(true);

    try {
      await createInventoryAdjustment(company.id, {
        warehouse_id: warehouseId,
        bin_id: binId || null,
        item_id: itemId,
        counted_quantity: Number(counted),
        ...(Number(counted) > Number(selectedBalance?.quantity || 0) ? { unit_cost: Number(unitCost) } : {}),
        ...trackingPayload,
        reason: reason.trim(),
        reference: reference.trim(),
      });

      setNotice(t.success);
      setCounted("");
      setUnitCost("");
      setLotCountsText("");
      setSerialCountsText("");
      setReason("");
      setReference("");

      if (onSuccess) {
        await onSuccess();
      }

      const updatedBalances = await getInventoryBalances(
        company.id,
        warehouseId
      );

      setWarehouseBalances(
        Array.isArray(updatedBalances) ? updatedBalances : []
      );
    } catch (err) {
      setError(err.message || t.required);
    } finally {
      setSaving(false);
    }
  }

  return (
    <section
      className="inv-panel nova-inventory-adjustment"
      dir={rtl ? "rtl" : "ltr"}
    >
      <style>{adjustmentStyles}</style>

      <div className="inv-head">
        <h2>
          <ClipboardCheck
            size={15}
            style={{
              verticalAlign: "middle",
              marginInlineEnd: 7,
            }}
          />
          {t.title}
        </h2>
      </div>

      {warehouses.length === 0 || items.length === 0 ? (
        <div className="inv-empty">{t.noData}</div>
      ) : (
        <form onSubmit={submit}>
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

          <div className="inv-form">
            <div className="inv-field">
              <label>{t.warehouse}</label>
              <select
                required
                value={warehouseId}
                onChange={(e) => {
                  setWarehouseId(e.target.value);
                  setBinId("");
                  setItemId("");
                  setCounted("");
                  setLotCountsText("");
                  setSerialCountsText("");
                  setError("");
                  setNotice("");
                }}
              >
                <option value="">{t.select}</option>
                {warehouses.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="inv-field">
              <label>{language === "ar" ? "الموقع الداخلي" : language === "fr" ? "Emplacement" : "Bin / location"}</label>
              <select value={binId} onChange={(e) => { setBinId(e.target.value); setItemId(""); setCounted(""); setLotCountsText(""); setSerialCountsText(""); }}>
                <option value="">{t.select}</option>
                {bins.filter((bin) => bin.warehouse_id === warehouseId).map((bin) => (
                  <option key={bin.id} value={bin.id}>{bin.bin_code} — {bin.name}{bin.is_default ? " ★" : ""}</option>
                ))}
              </select>
            </div>
            <div className="inv-field">
              <label>{t.item}</label>
              <select
                required
                value={itemId}
                onChange={(e) => {
                  setItemId(e.target.value);
                  setCounted("");
                  setLotCountsText("");
                  setSerialCountsText("");
                  setError("");
                }}
              >
                <option value="">{t.select}</option>
                {items
                  .filter((item) => item.is_active !== false)
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.sku} — {item.name} ({item.unit})
                    </option>
                  ))}
              </select>
            </div>

            {selectedItem?.tracking_mode === "serial" && (
              <div className="inv-field full">
                <label>{t.serialCounts}</label>
                <textarea
                  rows={5}
                  value={serialCountsText}
                  placeholder={"SN-001\nSN-002\nSN-003"}
                  onChange={(e) => setSerialCountsText(e.target.value)}
                />
                <span className="inv-balance-status">
                  {t.serialHelp}
                  {trackedSerials.length > 0 ? " · " + trackedSerials.map((serial) => serial.serial_number + (serial.status === "reserved" ? " (reserved)" : "")).join(" · ") : ""}
                </span>
              </div>
            )}
            {selectedItem?.tracking_mode === "lot" && (
              <div className="inv-field full">
                <label>{t.lotCounts}</label>
                <textarea
                  rows={4}
                  value={lotCountsText}
                  placeholder="LOT-001 | 4"
                  onChange={(e) => setLotCountsText(e.target.value)}
                />
                <span className="inv-balance-status">{t.lotHelp} {trackedLots.map((lot) => lot.lot_number + ": " + lot.quantity).join(" · ")}</span>
              </div>
            )}

            <div className="inv-field">
              <label>{t.system}</label>
              <input
                readOnly
                value={
                  balanceLoading
                    ? t.balanceLoading
                    : balanceError
                      ? t.balanceError
                      : selectedBalance
                        ? `${Number(selectedBalance.quantity).toLocaleString()} ${selectedItem?.unit || ""}`
                        : warehouseId && itemId
                          ? `0 ${selectedItem?.unit || ""}`
                          : ""
                }
              />
              {balanceLoading && (
                <span className="inv-balance-status">
                  {t.balanceLoading}
                </span>
              )}
            </div>

            <div className="inv-field">
              <label>{t.counted}</label>
              <input
                required
                type="number"
                min="0"
                step="0.0001"
                value={counted}
                onChange={(e) => setCounted(e.target.value)}
              />
            </div>

            {counted !== "" && Number(counted) > Number(selectedBalance?.quantity || 0) && (
              <div className="inv-field">
                <label>{t.unitCost}</label>
                <input required type="number" min="0" step="0.0001" value={unitCost} onChange={(e) => setUnitCost(e.target.value)} />
              </div>
            )}

            <div className="inv-field">
              <label>{t.reference}</label>
              <input
                required
                maxLength={120}
                value={reference}
                onChange={(e) => setReference(e.target.value)}
              />
            </div>

            <div className="inv-field full">
              <label>{t.reason}</label>
              <textarea
                required
                minLength={3}
                maxLength={1000}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </div>
          </div>

          <div className="inv-actions">
            <button
              className="inv-btn inv-primary"
              disabled={
                saving ||
                balanceLoading ||
                Boolean(balanceError) ||
                !warehouseId ||
                !itemId
              }
            >
              {saving ? t.saving : t.submit}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
