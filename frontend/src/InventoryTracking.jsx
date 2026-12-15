import { useEffect, useMemo, useState } from "react";
import { RefreshCw, AlertTriangle, Boxes, Hash, History } from "lucide-react";
import {
  getInventoryLots,
  getInventoryLotBalances,
  getInventorySerials,
  getInventoryTrackingHistory,
} from "./services/inventory";

const words = {
  ar: {
    title: "تتبع الدُفعات والأرقام التسلسلية",
    lots: "الدُفعات",
    serials: "الأرقام التسلسلية",
    history: "سجل التتبع",
    item: "الصنف",
    allItems: "كل الأصناف",
    warehouse: "المستودع",
    allWarehouses: "كل المستودعات",
    lot: "رقم الدفعة",
    serial: "الرقم التسلسلي",
    bin: "الموقع",
    quantity: "الكمية",
    manufacture: "تاريخ التصنيع",
    expiry: "تاريخ الانتهاء",
    status: "الحالة",
    movement: "نوع الحركة",
    date: "التاريخ",
    reference: "المرجع",
    noLots: "لا توجد أرصدة دفعات حالياً.",
    noSerials: "لا توجد أرقام تسلسلية مسجلة.",
    noHistory: "لا يوجد سجل تتبع بعد.",
    refresh: "تحديث",
    loading: "جارٍ تحميل بيانات التتبع...",
    expired: "منتهية",
    expiring: "قريبة الانتهاء",
    available: "متاح",
    in_stock: "متاح",
    reserved: "محجوز",
    issued: "مصروف",
    returned: "مرتجع",
    missing: "مفقود",
    error: "تعذر تحميل بيانات التتبع.",
  },
  fr: {
    title: "Traçabilité des lots et numéros de série",
    lots: "Lots",
    serials: "Numéros de série",
    history: "Historique",
    item: "Article",
    allItems: "Tous les articles",
    warehouse: "Entrepôt",
    allWarehouses: "Tous les entrepôts",
    lot: "Numéro de lot",
    serial: "Numéro de série",
    bin: "Emplacement",
    quantity: "Quantité",
    manufacture: "Fabrication",
    expiry: "Expiration",
    status: "Statut",
    movement: "Mouvement",
    date: "Date",
    reference: "Référence",
    noLots: "Aucun solde de lot.",
    noSerials: "Aucun numéro de série enregistré.",
    noHistory: "Aucun historique de traçabilité.",
    refresh: "Actualiser",
    loading: "Chargement des données...",
    expired: "Expiré",
    expiring: "Bientôt expiré",
    available: "Disponible",
    in_stock: "Disponible",
    reserved: "Réservé",
    issued: "Sorti",
    returned: "Retourné",
    missing: "Manquant",
    error: "Impossible de charger les données.",
  },
  en: {
    title: "Lot and Serial Traceability",
    lots: "Lots",
    serials: "Serial numbers",
    history: "Tracking history",
    item: "Item",
    allItems: "All items",
    warehouse: "Warehouse",
    allWarehouses: "All warehouses",
    lot: "Lot number",
    serial: "Serial number",
    bin: "Bin",
    quantity: "Quantity",
    manufacture: "Manufacture date",
    expiry: "Expiry date",
    status: "Status",
    movement: "Movement",
    date: "Date",
    reference: "Reference",
    noLots: "No lot balances found.",
    noSerials: "No serial numbers registered.",
    noHistory: "No tracking history yet.",
    refresh: "Refresh",
    loading: "Loading tracking data...",
    expired: "Expired",
    expiring: "Expiring soon",
    available: "Available",
    in_stock: "Available",
    reserved: "Reserved",
    issued: "Issued",
    returned: "Returned",
    missing: "Missing",
    error: "Could not load tracking data.",
  },
};

function dateText(value) {
  return value ? new Date(value).toLocaleDateString() : "—";
}

export default function InventoryTracking({ company, items = [], warehouses = [], bins = [], language = "en" }) {
  const t = words[language] || words.en;
  const [tab, setTab] = useState("lots");
  const [itemId, setItemId] = useState("");
  const [warehouseId, setWarehouseId] = useState("");
  const [lots, setLots] = useState([]);
  const [lotBalances, setLotBalances] = useState([]);
  const [serials, setSerials] = useState([]);
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  async function load() {
    if (!company?.id) return;
    setLoading(true);
    setError("");
    try {
      const filters = { item_id: itemId, warehouse_id: warehouseId };
      const [lotRows, balanceRows, serialRows, historyRows] = await Promise.all([
        getInventoryLots(company.id, itemId),
        getInventoryLotBalances(company.id, filters),
        getInventorySerials(company.id, filters),
        getInventoryTrackingHistory(company.id, { item_id: itemId }),
      ]);
      setLots(lotRows || []);
      setLotBalances(balanceRows || []);
      setSerials(serialRows || []);
      setHistory(historyRows || []);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load(); }, [company?.id, itemId, warehouseId]);

  const lotCount = useMemo(() => lots.length, [lots]);
  const statusLabel = (value) => t[value] || value || "—";

  return (
    <div className="inv-panel">
      <div className="inv-head">
        <div>
          <h2>{t.title}</h2>
          <span className="inv-muted">{lotCount} · {t.lots} · {serials.length} · {t.serials}</span>
        </div>
        <button type="button" className="inv-btn" onClick={load} disabled={loading}>
          <RefreshCw size={14} /> {t.refresh}
        </button>
      </div>

      <div className="inv-form" style={{ marginBottom: 12 }}>
        <div className="inv-field">
          <label>{t.item}</label>
          <select value={itemId} onChange={(e) => setItemId(e.target.value)}>
            <option value="">{t.allItems}</option>
            {items.map((item) => <option key={item.id} value={item.id}>{item.sku} — {item.name}</option>)}
          </select>
        </div>
        <div className="inv-field">
          <label>{t.warehouse}</label>
          <select value={warehouseId} onChange={(e) => setWarehouseId(e.target.value)}>
            <option value="">{t.allWarehouses}</option>
            {warehouses.map((warehouse) => <option key={warehouse.id} value={warehouse.id}>{warehouse.name}</option>)}
          </select>
        </div>
      </div>

      <nav className="inv-tabs" style={{ marginBottom: 12 }}>
        <button type="button" className={`inv-tab ${tab === "lots" ? "active" : ""}`} onClick={() => setTab("lots")}><Boxes size={14} /> {t.lots}</button>
        <button type="button" className={`inv-tab ${tab === "serials" ? "active" : ""}`} onClick={() => setTab("serials")}><Hash size={14} /> {t.serials}</button>
        <button type="button" className={`inv-tab ${tab === "history" ? "active" : ""}`} onClick={() => setTab("history")}><History size={14} /> {t.history}</button>
      </nav>

      {error && <div className="inv-alert inv-error"><AlertTriangle size={14} /> {error}</div>}
      {loading ? <div className="inv-empty">{t.loading}</div> : (
        <>
          {tab === "lots" && (lotBalances.length ? (
            <div className="inv-table-wrap"><table><thead><tr>
              <th>{t.item}</th><th>{t.lot}</th><th>{t.warehouse}</th><th>{t.bin}</th><th>{t.quantity}</th><th>{t.manufacture}</th><th>{t.expiry}</th><th>{t.status}</th>
            </tr></thead><tbody>{lotBalances.map((row) => {
              const expiry = row.expiry_date ? new Date(row.expiry_date) : null;
              const days = expiry ? (expiry.getTime() - Date.now()) / 86400000 : null;
              const expired = days !== null && days < 0;
              const expiring = days !== null && days >= 0 && days <= 30;
              const item = items.find((entry) => entry.id === row.item_id);
              const warehouse = warehouses.find((entry) => entry.id === row.warehouse_id);
              const bin = bins.find((entry) => entry.id === row.bin_id);
              return <tr key={row.id}><td>{item?.name || row.item_id}</td><td><strong>{row.lot_number}</strong></td><td>{warehouse?.name || row.warehouse_id}</td><td>{bin?.bin_code || row.bin_id}</td><td>{Number(row.quantity).toLocaleString()}</td><td>{dateText(row.manufacture_date)}</td><td>{dateText(row.expiry_date)}</td><td>{expired ? <span className="inv-alert inv-error">{t.expired}</span> : expiring ? <span className="inv-alert">{t.expiring}</span> : "—"}</td></tr>;
            })}</tbody></table></div>
          ) : <div className="inv-empty">{t.noLots}</div>)}

          {tab === "serials" && (serials.length ? (
            <div className="inv-table-wrap"><table><thead><tr><th>{t.item}</th><th>{t.serial}</th><th>{t.warehouse}</th><th>{t.bin}</th><th>{t.status}</th></tr></thead><tbody>
              {serials.map((row) => {
                const item = items.find((entry) => entry.id === row.item_id);
                const warehouse = warehouses.find((entry) => entry.id === row.current_warehouse_id);
                const bin = bins.find((entry) => entry.id === row.current_bin_id);
                return <tr key={row.id}><td>{item?.name || row.item_id}</td><td><strong>{row.serial_number}</strong></td><td>{warehouse?.name || "—"}</td><td>{bin?.bin_code || "—"}</td><td>{statusLabel(row.status)}</td></tr>;
              })}
            </tbody></table></div>
          ) : <div className="inv-empty">{t.noSerials}</div>)}

          {tab === "history" && (history.length ? (
            <div className="inv-table-wrap"><table><thead><tr><th>{t.item}</th><th>{t.movement}</th><th>{t.lot} / {t.serial}</th><th>{t.quantity}</th><th>{t.reference}</th><th>{t.date}</th></tr></thead><tbody>
              {history.map((row) => {
                const item = items.find((entry) => entry.id === row.item_id);
                const lot = lots.find((entry) => entry.id === row.lot_id);
                const serial = serials.find((entry) => entry.id === row.serial_id);
                return <tr key={row.tracking_id}><td>{item?.name || row.item_id}</td><td>{row.movement_type}</td><td>{lot?.lot_number || serial?.serial_number || row.lot_id || row.serial_id}</td><td>{Number(row.quantity).toLocaleString()}</td><td>{row.reference_id || "—"}</td><td>{row.created_at ? new Date(row.created_at).toLocaleString() : "—"}</td></tr>;
              })}
            </tbody></table></div>
          ) : <div className="inv-empty">{t.noHistory}</div>)}
        </>
      )}
    </div>
  );
}
