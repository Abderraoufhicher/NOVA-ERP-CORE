import React, { useCallback, useEffect, useState } from "react";
import {
  listManufacturing, createManufacturing, updateManufacturing,
  manufacturingVersionAction, getBomEstimatedCost,
  listProductionOrders, createProductionOrder,
  getAutomationConfig, saveAutomationConfig, listProductionDemands,
  productionDemandAction, listAutomationEvents, retryAutomationEvent,
  createMrpRun, listMrpRuns, getMrpRun, listMrpRecommendations,
  mrpRecommendationAction, getManufacturingCapacity,
  getSalesItems, getSalesWarehouses,
} from "./services/api";
import {
  MFG_MASTER_WRITE_ROLES, MFG_ACTIVATE_ROLES, MFG_PLANNER_ROLES,
  MFG_PROCESS_ROLES, MFG_COST_VIEW_ROLES, PRODUCTION_ORDER_STATUSES,
  hasRole, humanize,
} from "./services/operationsPaths";
import {
  commonLabels, Field, Badge, statusTone, Metric, Tabs, DataTable,
  KeyValues, cardStyle, formStyle, fmtDate, nameOf,
} from "./OperationsShared";
import ManufacturingOrderDetail from "./ManufacturingOrderDetail";

// Batch M5: manufacturing workspace over the M1-M3 APIs. Dashboard
// metrics are derived from the real order/demand/recommendation
// lists (there is no manufacturing dashboard endpoint). Cost fields
// render only for MFG_COST_VIEW_ROLES; the server enforces access.
const labels = {
  ar: {
    title: "التصنيع", subtitle: "المصانع وقوائم المواد وأوامر الإنتاج والأتمتة وتخطيط الاحتياجات",
    dashboard: "لوحة المؤشرات", master: "البيانات الأساسية", boms: "قوائم المواد",
    orders: "أوامر الإنتاج", automation: "الأتمتة والطلبات", mrp: "تخطيط الاحتياجات MRP",
    capacity: "الطاقة الإنتاجية", factories: "المصانع", lines: "خطوط الإنتاج",
    workCenters: "مراكز العمل", machines: "الآلات", configs: "إعدادات المنتجات",
    routings: "مسارات العمليات", openOrders: "أوامر مفتوحة", overdue: "متأخرة",
    inProgress: "قيد التنفيذ", completed: "مكتملة", blockedDemands: "طلبات محظورة",
    delayedDemands: "طلبات مهددة بالتأخير", pendingRecs: "توصيات MRP معلقة",
    activeBoms: "قوائم مواد نشطة", machineAlerts: "آلات صيانة/معطلة",
    location: "الموقع", timezone: "المنطقة الزمنية", factory: "المصنع",
    line: "خط الإنتاج", workCenter: "مركز العمل", machine: "الآلة",
    capacityPerDay: "الطاقة/يوم", laborRate: "أجرة العمالة/ساعة",
    machineRate: "تكلفة الآلة/ساعة", capacityHours: "ساعات الطاقة/يوم",
    efficiency: "الكفاءة %", manufacturer: "الشركة المصنعة", model: "الطراز",
    serial: "الرقم التسلسلي", hourlyRate: "التكلفة/ساعة",
    capacityPerHour: "الطاقة/ساعة", toggleActive: "تفعيل/تعطيل",
    procurementType: "نوع التوريد", leadTime: "مهلة التوريد (أيام)",
    safetyStock: "مخزون الأمان", lotRule: "قاعدة حجم الدفعة",
    effectiveFrom: "ساري من", effectiveTo: "ساري حتى",
    outputQty: "كمية الإخراج", outputUnit: "وحدة الإخراج",
    scrap: "نسبة الهالك %", component: "المكوّن", unit: "الوحدة",
    addLine: "إضافة سطر", remove: "حذف", activate: "تفعيل",
    obsolete: "إيقاف", newVersion: "إصدار جديد", estimatedCost: "التكلفة التقديرية",
    materialCost: "تكلفة المواد", operationCost: "تكلفة العمليات",
    totalCost: "التكلفة الإجمالية", unitCost: "تكلفة الوحدة",
    costIncomplete: "التكلفة غير مكتملة: أسعار مكونات مفقودة",
    costRestricted: "التكاليف مقيدة لأدوار الإنتاج والمالية",
    linesCount: "سطور", operations: "العمليات", sequence: "التسلسل",
    setupMinutes: "إعداد (دقيقة)", runMinutes: "تشغيل/وحدة (دقيقة)",
    qualityCheckpoint: "نقطة فحص جودة", addOperation: "إضافة عملية",
    batchQty: "كمية الدفعة", dueDate: "تاريخ الاستحقاق",
    plannedQty: "الكمية المخططة", produced: "المنتج", accepted: "المقبول",
    rejected: "المرفوض", remaining: "المتبقي", overdueOnly: "المتأخرة فقط",
    sourceWarehouse: "مستودع المصدر", destWarehouse: "مستودع الوجهة",
    plannedStart: "البدء المخطط", bom: "قائمة المواد", routing: "مسار العمليات",
    enabled: "مفعّلة", trigger: "حالة التشغيل", autoDemand: "إنشاء طلب تلقائي",
    autoOrder: "إنشاء أمر إنتاج تلقائي", autoApprove: "اعتماد تلقائي",
    manualRelease: "إفراج يدوي", consolidation: "تجميع الطلبات",
    defaultPriority: "الأولوية الافتراضية", productionLead: "مهلة الإنتاج (أيام)",
    procurementLead: "مهلة الشراء (أيام)", deliveryBuffer: "هامش التسليم (أيام)",
    saveConfig: "حفظ الإعدادات", notConfigured: "الأتمتة غير مهيأة بعد",
    demands: "طلبات الإنتاج", outcome: "النتيجة", requiredQty: "المطلوب",
    toProduce: "للإنتاج", expectedDelivery: "التسليم المتوقع",
    blockedReason: "سبب الحظر", recalculate: "إعادة حساب",
    approveChange: "اعتماد التغيير", events: "أحداث الأتمتة", retry: "إعادة محاولة",
    attempts: "المحاولات", runMrp: "تشغيل MRP", horizon: "الأفق (أيام)",
    autoPurchaseRequests: "إنشاء طلبات شراء تلقائيًا", runs: "تشغيلات MRP",
    recommendations: "التوصيات", type: "النوع", netRequirement: "صافي الاحتياج",
    recommendedQty: "الكمية الموصى بها", requiredDate: "تاريخ الاحتياج",
    suggestedStart: "البدء المقترح", createPurchaseRequest: "إنشاء طلب شراء",
    createProductionOrder: "إنشاء أمر إنتاج", markActioned: "تسجيل كمنفذة",
    dismiss: "تجاهل", fromDate: "من تاريخ", toDate: "إلى تاريخ",
    plannedMinutes: "دقائق مخططة", actualMinutes: "دقائق فعلية",
    downtime: "دقائق التوقف", utilization: "الاستغلال %",
    openOperations: "عمليات مفتوحة", apply: "تطبيق",
    ordersByStatus: "الأوامر حسب الحالة", recentOrders: "أحدث أوامر الإنتاج",
  },
  en: {
    title: "Manufacturing",
    subtitle: "Factories, BOMs, production orders, automation and MRP",
    dashboard: "Dashboard", master: "Master data", boms: "Bills of material",
    orders: "Production orders", automation: "Automation & demands",
    mrp: "MRP", capacity: "Capacity", factories: "Factories",
    lines: "Production lines", workCenters: "Work centers",
    machines: "Machines", configs: "Product configs", routings: "Routings",
    openOrders: "Open orders", overdue: "Overdue", inProgress: "In progress",
    completed: "Completed", blockedDemands: "Blocked demands",
    delayedDemands: "Delayed demands", pendingRecs: "Pending MRP recommendations",
    activeBoms: "Active BOMs", machineAlerts: "Machines in maintenance/broken",
    location: "Location", timezone: "Timezone", factory: "Factory",
    line: "Production line", workCenter: "Work center", machine: "Machine",
    capacityPerDay: "Capacity/day", laborRate: "Labor rate/hour",
    machineRate: "Machine rate/hour", capacityHours: "Capacity hours/day",
    efficiency: "Efficiency %", manufacturer: "Manufacturer", model: "Model",
    serial: "Serial number", hourlyRate: "Hourly cost rate",
    capacityPerHour: "Capacity/hour", toggleActive: "Activate/deactivate",
    procurementType: "Procurement type", leadTime: "Lead time (days)",
    safetyStock: "Safety stock", lotRule: "Lot sizing rule",
    effectiveFrom: "Effective from", effectiveTo: "Effective to",
    outputQty: "Output quantity", outputUnit: "Output unit",
    scrap: "Scrap %", component: "Component", unit: "Unit",
    addLine: "Add line", remove: "Remove", activate: "Activate",
    obsolete: "Obsolete", newVersion: "New version",
    estimatedCost: "Estimated cost", materialCost: "Material cost",
    operationCost: "Operation cost", totalCost: "Total cost",
    unitCost: "Unit cost",
    costIncomplete: "Cost incomplete: missing component prices",
    costRestricted: "Costs are restricted to production/finance roles",
    linesCount: "Lines", operations: "Operations", sequence: "Sequence",
    setupMinutes: "Setup (min)", runMinutes: "Run/unit (min)",
    qualityCheckpoint: "Quality checkpoint", addOperation: "Add operation",
    batchQty: "Batch quantity", dueDate: "Due date",
    plannedQty: "Planned qty", produced: "Produced", accepted: "Accepted",
    rejected: "Rejected", remaining: "Remaining", overdueOnly: "Overdue only",
    sourceWarehouse: "Source warehouse", destWarehouse: "Destination warehouse",
    plannedStart: "Planned start", bom: "BOM", routing: "Routing",
    enabled: "Enabled", trigger: "Trigger status",
    autoDemand: "Auto-create demand", autoOrder: "Auto-create production order",
    autoApprove: "Auto-approve order", manualRelease: "Manual release approval",
    consolidation: "Consolidation", defaultPriority: "Default priority",
    productionLead: "Production lead (days)",
    procurementLead: "Procurement lead (days)",
    deliveryBuffer: "Delivery buffer (days)", saveConfig: "Save configuration",
    notConfigured: "Automation is not configured yet",
    demands: "Production demands", outcome: "Outcome",
    requiredQty: "Required qty", toProduce: "To produce",
    expectedDelivery: "Expected delivery", blockedReason: "Blocked reason",
    recalculate: "Recalculate", approveChange: "Approve change",
    events: "Automation events", retry: "Retry", attempts: "Attempts",
    runMrp: "Run MRP", horizon: "Horizon (days)",
    autoPurchaseRequests: "Auto-create purchase requests",
    runs: "MRP runs", recommendations: "Recommendations", type: "Type",
    netRequirement: "Net requirement", recommendedQty: "Recommended qty",
    requiredDate: "Required date", suggestedStart: "Suggested start",
    createPurchaseRequest: "Create purchase request",
    createProductionOrder: "Create production order",
    markActioned: "Mark actioned", dismiss: "Dismiss",
    fromDate: "From date", toDate: "To date",
    plannedMinutes: "Planned minutes", actualMinutes: "Actual minutes",
    downtime: "Downtime minutes", utilization: "Utilization %",
    openOperations: "Open operations", apply: "Apply",
    ordersByStatus: "Orders by status", recentOrders: "Recent production orders",
  },
  fr: {
    title: "Fabrication",
    subtitle: "Usines, nomenclatures, ordres de production, automatisation et MRP",
    dashboard: "Tableau de bord", master: "Données de base",
    boms: "Nomenclatures", orders: "Ordres de production",
    automation: "Automatisation et demandes", mrp: "MRP",
    capacity: "Capacité", factories: "Usines", lines: "Lignes de production",
    workCenters: "Centres de travail", machines: "Machines",
    configs: "Config. produits", routings: "Gammes",
    openOrders: "Ordres ouverts", overdue: "En retard",
    inProgress: "En cours", completed: "Terminés",
    blockedDemands: "Demandes bloquées", delayedDemands: "Demandes en retard",
    pendingRecs: "Recommandations MRP en attente",
    activeBoms: "Nomenclatures actives",
    machineAlerts: "Machines en maintenance/en panne",
    location: "Emplacement", timezone: "Fuseau horaire", factory: "Usine",
    line: "Ligne de production", workCenter: "Centre de travail",
    machine: "Machine", capacityPerDay: "Capacité/jour",
    laborRate: "Main-d'œuvre/heure", machineRate: "Machine/heure",
    capacityHours: "Heures de capacité/jour", efficiency: "Efficacité %",
    manufacturer: "Fabricant", model: "Modèle", serial: "N° de série",
    hourlyRate: "Coût horaire", capacityPerHour: "Capacité/heure",
    toggleActive: "Activer/désactiver", procurementType: "Type d'approvisionnement",
    leadTime: "Délai (jours)", safetyStock: "Stock de sécurité",
    lotRule: "Règle de lot", effectiveFrom: "Valide dès",
    effectiveTo: "Valide jusqu'à", outputQty: "Quantité produite",
    outputUnit: "Unité de sortie", scrap: "Rebut %", component: "Composant",
    unit: "Unité", addLine: "Ajouter une ligne", remove: "Retirer",
    activate: "Activer", obsolete: "Rendre obsolète",
    newVersion: "Nouvelle version", estimatedCost: "Coût estimé",
    materialCost: "Coût matière", operationCost: "Coût des opérations",
    totalCost: "Coût total", unitCost: "Coût unitaire",
    costIncomplete: "Coût incomplet : prix de composants manquants",
    costRestricted: "Coûts réservés aux rôles production/finance",
    linesCount: "Lignes", operations: "Opérations", sequence: "Séquence",
    setupMinutes: "Réglage (min)", runMinutes: "Production/unité (min)",
    qualityCheckpoint: "Contrôle qualité", addOperation: "Ajouter une opération",
    batchQty: "Quantité de lot", dueDate: "Échéance",
    plannedQty: "Qté planifiée", produced: "Produit", accepted: "Accepté",
    rejected: "Rejeté", remaining: "Restant", overdueOnly: "En retard seulement",
    sourceWarehouse: "Entrepôt source", destWarehouse: "Entrepôt destination",
    plannedStart: "Début planifié", bom: "Nomenclature", routing: "Gamme",
    enabled: "Activée", trigger: "Statut déclencheur",
    autoDemand: "Créer la demande auto", autoOrder: "Créer l'ordre auto",
    autoApprove: "Approuver auto", manualRelease: "Lancement manuel",
    consolidation: "Consolidation", defaultPriority: "Priorité par défaut",
    productionLead: "Délai production (jours)",
    procurementLead: "Délai achats (jours)",
    deliveryBuffer: "Marge de livraison (jours)",
    saveConfig: "Enregistrer la configuration",
    notConfigured: "Automatisation non configurée",
    demands: "Demandes de production", outcome: "Résultat",
    requiredQty: "Qté requise", toProduce: "À produire",
    expectedDelivery: "Livraison prévue", blockedReason: "Motif de blocage",
    recalculate: "Recalculer", approveChange: "Approuver le changement",
    events: "Événements d'automatisation", retry: "Réessayer",
    attempts: "Tentatives", runMrp: "Lancer le MRP", horizon: "Horizon (jours)",
    autoPurchaseRequests: "Créer les demandes d'achat auto",
    runs: "Exécutions MRP", recommendations: "Recommandations", type: "Type",
    netRequirement: "Besoin net", recommendedQty: "Qté recommandée",
    requiredDate: "Date requise", suggestedStart: "Début suggéré",
    createPurchaseRequest: "Créer une demande d'achat",
    createProductionOrder: "Créer un ordre de production",
    markActioned: "Marquer comme traitée", dismiss: "Ignorer",
    fromDate: "Du", toDate: "Au", plannedMinutes: "Minutes planifiées",
    actualMinutes: "Minutes réelles", downtime: "Minutes d'arrêt",
    utilization: "Utilisation %", openOperations: "Opérations ouvertes",
    apply: "Appliquer", ordersByStatus: "Ordres par statut",
    recentOrders: "Ordres de production récents",
  },
};

const clean = (payload) => Object.fromEntries(
  Object.entries(payload).map(([key, value]) => [
    key, value === "" ? null : value]));
const today = () => new Date().toISOString().slice(0, 10);

export default function ManufacturingWorkspace({ company, language = "en", userRole }) {
  const t = { ...commonLabels.en, ...(commonLabels[language] || {}),
    ...labels.en, ...(labels[language] || {}) };
  const [tab, setTab] = useState("dashboard");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [data, setData] = useState({
    factories: [], lines: [], workCenters: [], machines: [], configs: [],
    routings: [], boms: [], orders: [], demands: [], events: [],
    mrpRuns: [], recommendations: [], capacity: [], items: [],
    warehouses: [], automation: null,
  });
  const [selectedOrderId, setSelectedOrderId] = useState("");
  const canWriteMaster = hasRole(MFG_MASTER_WRITE_ROLES, userRole);
  const canActivate = hasRole(MFG_ACTIVATE_ROLES, userRole);
  const canPlan = hasRole(MFG_PLANNER_ROLES, userRole);
  const canProcess = hasRole(MFG_PROCESS_ROLES, userRole);
  const canViewCost = hasRole(MFG_COST_VIEW_ROLES, userRole);

  const load = useCallback(async () => {
    if (!company?.id) return;
    setLoading(true); setError("");
    const safe = (promise) => promise.catch(() => []);
    try {
      const [factories, lines, workCenters, machines, configs, routings,
        boms, orders, demands, events, mrpRuns, recommendations,
        capacity, items, warehouses, automation] = await Promise.all([
        listManufacturing(company.id, "factories"),
        safe(listManufacturing(company.id, "production-lines")),
        safe(listManufacturing(company.id, "work-centers")),
        safe(listManufacturing(company.id, "machines")),
        safe(listManufacturing(company.id, "product-configs")),
        safe(listManufacturing(company.id, "routings")),
        safe(listManufacturing(company.id, "boms")),
        safe(listProductionOrders(company.id)),
        safe(listProductionDemands(company.id)),
        safe(listAutomationEvents(company.id)),
        safe(listMrpRuns(company.id)),
        safe(listMrpRecommendations(company.id)),
        safe(getManufacturingCapacity(company.id)),
        safe(getSalesItems(company.id)),
        safe(getSalesWarehouses(company.id)),
        getAutomationConfig(company.id).catch(() => null),
      ]);
      setData({
        factories: factories || [], lines, workCenters, machines, configs,
        routings, boms, orders, demands, events, mrpRuns, recommendations,
        capacity, items, warehouses, automation,
      });
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }, [company?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load(); }, [load]);

  async function run(action) {
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await action();
      setNotice(t.saved);
      await load();
      return result;
    } catch (err) {
      setError(err.message || t.error);
      return null;
    } finally {
      setBusy(false);
    }
  }

  const itemName = (id) => nameOf(data.items, id,
    (i) => `${i.sku} — ${i.name}`);
  const warehouseName = (id) => nameOf(data.warehouses, id,
    (w) => `${w.warehouse_code} — ${w.name}`);
  const factoryName = (id) => nameOf(data.factories, id,
    (f) => `${f.code} — ${f.name}`);
  const lineName = (id) => nameOf(data.lines, id,
    (l) => `${l.code} — ${l.name}`);
  const centerName = (id) => nameOf(data.workCenters, id,
    (c) => `${c.code} — ${c.name}`);

  const selectOptions = (rows, render) => rows.map((row) => (
    <option key={row.id} value={row.id}>{render(row)}</option>));

  // ---------------------------------------------------------- dashboard
  function dashboard() {
    const open = data.orders.filter((o) => !["completed", "closed",
      "cancelled"].includes(o.status));
    const byStatus = {};
    data.orders.forEach((o) => { byStatus[o.status] = (byStatus[o.status] || 0) + 1; });
    return (
      <div style={{ display: "grid", gap: 16 }}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
          <Metric label={t.openOrders} value={open.length} />
          <Metric label={t.overdue}
            value={data.orders.filter((o) => o.is_overdue).length} />
          <Metric label={t.inProgress} value={data.orders.filter(
            (o) => ["in_progress", "partially_completed"].includes(o.status)).length} />
          <Metric label={t.completed} value={data.orders.filter(
            (o) => ["completed", "closed"].includes(o.status)).length} />
          <Metric label={t.blockedDemands} value={data.demands.filter(
            (d) => d.status === "blocked" || d.blocked_reason).length} />
          <Metric label={t.delayedDemands}
            value={data.demands.filter((d) => d.is_delayed).length} />
          <Metric label={t.pendingRecs} value={data.recommendations.filter(
            (r) => r.status === "pending").length} />
          <Metric label={t.activeBoms} value={data.boms.filter(
            (b) => b.status === "active").length} />
          <Metric label={t.machineAlerts} value={data.machines.filter(
            (m) => ["maintenance", "broken"].includes(m.status)).length} />
        </div>
        <div style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.ordersByStatus}</h3>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            {Object.entries(byStatus).map(([status, count]) => (
              <span key={status}><Badge value={status}
                tone={statusTone(status)} /> {count}</span>
            ))}
            {!data.orders.length && <span>{t.empty}</span>}
          </div>
        </div>
        <div style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.recentOrders}</h3>
          {orderTable(data.orders.slice(-10).reverse())}
        </div>
      </div>
    );
  }

  function orderTable(rows) {
    return (
      <DataTable t={t} rows={rows}
        searchKeys={["order_number", "status", (o) => itemName(o.item_id)]}
        columns={[
          { key: "order_number", label: t.number },
          { key: "item", label: t.item, render: (o) => itemName(o.item_id) },
          { key: "status", label: t.status, render: (o) => (
            <><Badge value={o.status} tone={statusTone(o.status)} />
              {o.is_overdue && <> <Badge value={t.overdue} tone="danger" /></>}</>) },
          { key: "planned", label: t.plannedQty,
            render: (o) => `${o.planned_quantity} ${o.unit || ""}` },
          { key: "produced", label: t.produced,
            render: (o) => o.produced_quantity },
          { key: "remaining", label: t.remaining,
            render: (o) => o.remaining_quantity },
          { key: "due", label: t.dueDate, render: (o) => fmtDate(o.due_date) },
          { key: "actions", label: t.actions, render: (o) => (
            <button type="button" disabled={busy}
              onClick={() => { setSelectedOrderId(o.id); setTab("orders"); }}>
              {t.details}</button>) },
        ]} />
    );
  }

  // ---------------------------------------------------------- master data
  const [masterResource, setMasterResource] = useState("factories");
  const [masterForm, setMasterForm] = useState({});
  const masterRows = {
    factories: data.factories, "production-lines": data.lines,
    "work-centers": data.workCenters, machines: data.machines,
    "product-configs": data.configs, routings: data.routings,
  }[masterResource] || [];

  function masterField(key, label, type = "text", required = false) {
    return (
      <Field label={label}>
        <input type={type} required={required} step="any"
          value={masterForm[key] || ""}
          onChange={(e) => setMasterForm({ ...masterForm, [key]: e.target.value })} />
      </Field>
    );
  }
  function masterSelect(key, label, rows, render, required = false) {
    return (
      <Field label={label}>
        <select required={required} value={masterForm[key] || ""}
          onChange={(e) => setMasterForm({ ...masterForm, [key]: e.target.value })}>
          <option value="">{t.choose}</option>
          {selectOptions(rows, render)}
        </select>
      </Field>
    );
  }

  function submitMaster(event) {
    event.preventDefault();
    const f = masterForm;
    let payload;
    if (masterResource === "factories") {
      payload = clean({ code: f.code, name: f.name, location: f.location,
        timezone: f.timezone });
    } else if (masterResource === "production-lines") {
      payload = clean({ factory_id: f.factory_id, code: f.code, name: f.name,
        capacity_per_day: f.capacity_per_day });
    } else if (masterResource === "work-centers") {
      payload = clean({ factory_id: f.factory_id,
        production_line_id: f.production_line_id, code: f.code, name: f.name,
        labor_rate_per_hour: f.labor_rate_per_hour || "0",
        machine_rate_per_hour: f.machine_rate_per_hour || "0",
        capacity_hours_per_day: f.capacity_hours_per_day,
        efficiency_percent: f.efficiency_percent || "100" });
    } else if (masterResource === "machines") {
      payload = clean({ work_center_id: f.work_center_id, code: f.code,
        name: f.name, manufacturer: f.manufacturer, model: f.model,
        serial_number: f.serial_number, status: f.status || "active",
        hourly_cost_rate: f.hourly_cost_rate,
        capacity_per_hour: f.capacity_per_hour });
    } else if (masterResource === "product-configs") {
      payload = clean({ item_id: f.item_id,
        procurement_type: f.procurement_type || "make",
        default_factory_id: f.default_factory_id,
        default_production_line_id: f.default_production_line_id,
        default_warehouse_id: f.default_warehouse_id,
        lot_sizing_rule: f.lot_sizing_rule || "lot_for_lot",
        fixed_lot_size: f.fixed_lot_size,
        minimum_order_quantity: f.minimum_order_quantity,
        maximum_order_quantity: f.maximum_order_quantity,
        lead_time_days: Number(f.lead_time_days || 0),
        safety_stock: f.safety_stock || "0",
        default_scrap_percent: f.default_scrap_percent || "0" });
    } else {
      payload = clean({ item_id: f.item_id, factory_id: f.factory_id,
        version: Number(f.version || 1), name: f.name,
        effective_from: f.effective_from || today(),
        effective_to: f.effective_to,
        batch_quantity: f.batch_quantity || "1",
        operations: (f.operations || []).map((op, index) => clean({
          sequence: index + 1, name: op.name,
          work_center_id: op.work_center_id,
          setup_minutes: op.setup_minutes || "0",
          run_minutes_per_unit: op.run_minutes_per_unit || "0",
          is_quality_checkpoint: Boolean(op.is_quality_checkpoint),
        })) });
    }
    run(async () => {
      await createManufacturing(company.id, masterResource, payload);
      setMasterForm({});
    });
  }

  function masterFormFields() {
    if (!canWriteMaster) return null;
    const codeName = <>{masterField("code", t.code, "text", true)}
      {masterField("name", t.name, "text", true)}</>;
    let fields;
    if (masterResource === "factories") {
      fields = <>{codeName}{masterField("location", t.location)}
        {masterField("timezone", t.timezone)}</>;
    } else if (masterResource === "production-lines") {
      fields = <>{masterSelect("factory_id", t.factory, data.factories,
        (x) => `${x.code} — ${x.name}`, true)}{codeName}
        {masterField("capacity_per_day", t.capacityPerDay, "number")}</>;
    } else if (masterResource === "work-centers") {
      fields = <>{masterSelect("factory_id", t.factory, data.factories,
        (x) => `${x.code} — ${x.name}`, true)}
        {masterSelect("production_line_id", t.line, data.lines,
          (x) => `${x.code} — ${x.name}`)}{codeName}
        {canViewCost && masterField("labor_rate_per_hour", t.laborRate, "number")}
        {canViewCost && masterField("machine_rate_per_hour", t.machineRate, "number")}
        {masterField("capacity_hours_per_day", t.capacityHours, "number")}
        {masterField("efficiency_percent", t.efficiency, "number")}</>;
    } else if (masterResource === "machines") {
      fields = <>{masterSelect("work_center_id", t.workCenter, data.workCenters,
        (x) => `${x.code} — ${x.name}`, true)}{codeName}
        {masterField("manufacturer", t.manufacturer)}
        {masterField("model", t.model)}{masterField("serial_number", t.serial)}
        <Field label={t.status}>
          <select value={masterForm.status || "active"}
            onChange={(e) => setMasterForm({ ...masterForm, status: e.target.value })}>
            {["active", "maintenance", "broken", "retired"].map((s) => (
              <option key={s} value={s}>{humanize(s)}</option>))}
          </select>
        </Field>
        {canViewCost && masterField("hourly_cost_rate", t.hourlyRate, "number")}
        {masterField("capacity_per_hour", t.capacityPerHour, "number")}</>;
    } else if (masterResource === "product-configs") {
      fields = <>{masterSelect("item_id", t.item, data.items,
        (x) => `${x.sku} — ${x.name}`, true)}
        <Field label={t.procurementType}>
          <select value={masterForm.procurement_type || "make"}
            onChange={(e) => setMasterForm({ ...masterForm, procurement_type: e.target.value })}>
            {["make", "buy", "make_or_buy"].map((s) => (
              <option key={s} value={s}>{humanize(s)}</option>))}
          </select>
        </Field>
        {masterSelect("default_factory_id", t.factory, data.factories,
          (x) => `${x.code} — ${x.name}`)}
        {masterSelect("default_production_line_id", t.line, data.lines,
          (x) => `${x.code} — ${x.name}`)}
        {masterSelect("default_warehouse_id", t.warehouse, data.warehouses,
          (x) => `${x.warehouse_code} — ${x.name}`)}
        <Field label={t.lotRule}>
          <select value={masterForm.lot_sizing_rule || "lot_for_lot"}
            onChange={(e) => setMasterForm({ ...masterForm, lot_sizing_rule: e.target.value })}>
            {["lot_for_lot", "fixed", "min_max"].map((s) => (
              <option key={s} value={s}>{humanize(s)}</option>))}
          </select>
        </Field>
        {masterField("fixed_lot_size", t.batchQty, "number")}
        {masterField("minimum_order_quantity", t.quantity, "number")}
        {masterField("maximum_order_quantity", t.quantity, "number")}
        {masterField("lead_time_days", t.leadTime, "number")}
        {masterField("safety_stock", t.safetyStock, "number")}
        {masterField("default_scrap_percent", t.scrap, "number")}</>;
    } else {
      const operations = masterForm.operations?.length
        ? masterForm.operations : [{ name: "", work_center_id: "" }];
      const setOp = (index, patch) => setMasterForm({
        ...masterForm,
        operations: operations.map((op, i) => (i === index ? { ...op, ...patch } : op)),
      });
      fields = <>{masterSelect("item_id", t.item, data.items,
        (x) => `${x.sku} — ${x.name}`, true)}
        {masterSelect("factory_id", t.factory, data.factories,
          (x) => `${x.code} — ${x.name}`)}
        {masterField("name", t.name, "text", true)}
        {masterField("version", t.version, "number", true)}
        {masterField("effective_from", t.effectiveFrom, "date", true)}
        {masterField("effective_to", t.effectiveTo, "date")}
        {masterField("batch_quantity", t.batchQty, "number")}
        <div style={{ display: "grid", gap: 8, flexBasis: "100%" }}>
          <strong>{t.operations}</strong>
          {operations.map((op, index) => (
            <div key={index} style={formStyle}>
              <span>{index + 1}</span>
              <Field label={t.name}>
                <input required value={op.name || ""}
                  onChange={(e) => setOp(index, { name: e.target.value })} />
              </Field>
              <Field label={t.workCenter}>
                <select required value={op.work_center_id || ""}
                  onChange={(e) => setOp(index, { work_center_id: e.target.value })}>
                  <option value="">{t.choose}</option>
                  {selectOptions(data.workCenters, (x) => `${x.code} — ${x.name}`)}
                </select>
              </Field>
              <Field label={t.setupMinutes}>
                <input type="number" step="any" value={op.setup_minutes || ""}
                  onChange={(e) => setOp(index, { setup_minutes: e.target.value })} />
              </Field>
              <Field label={t.runMinutes}>
                <input type="number" step="any" value={op.run_minutes_per_unit || ""}
                  onChange={(e) => setOp(index, { run_minutes_per_unit: e.target.value })} />
              </Field>
              <label>
                <input type="checkbox" checked={Boolean(op.is_quality_checkpoint)}
                  onChange={(e) => setOp(index, { is_quality_checkpoint: e.target.checked })} />
                {" "}{t.qualityCheckpoint}
              </label>
              {operations.length > 1 && (
                <button type="button" onClick={() => setMasterForm({
                  ...masterForm,
                  operations: operations.filter((_, i) => i !== index) })}>
                  {t.remove}</button>)}
            </div>
          ))}
          <button type="button" onClick={() => setMasterForm({
            ...masterForm, operations: [...operations, { name: "" }] })}>
            {t.addOperation}</button>
        </div></>;
    }
    return (
      <form onSubmit={submitMaster} style={formStyle}>
        {fields}
        <button type="submit" disabled={busy}>{t.create}</button>
      </form>
    );
  }

  function masterTable() {
    const toggle = (row) => canWriteMaster
      && ["factories", "production-lines", "work-centers"].includes(masterResource)
      ? (
        <button type="button" disabled={busy} onClick={() => run(() =>
          updateManufacturing(company.id, masterResource, row.id,
            { is_active: !row.is_active }))}>{t.toggleActive}</button>
      ) : null;
    const columns = [
      { key: "code", label: t.code,
        render: (r) => r.code || itemName(r.item_id) },
      { key: "name", label: t.name, render: (r) => r.name
        || humanize(r.procurement_type) },
      { key: "parent", label: t.factory, render: (r) => factoryName(
        r.factory_id || r.default_factory_id)
        !== "—" ? factoryName(r.factory_id || r.default_factory_id)
        : centerName(r.work_center_id) },
      { key: "status", label: t.status, render: (r) => (
        <Badge value={r.status || (r.is_active === false ? "inactive" : "active")}
          tone={statusTone(r.status || (r.is_active === false ? "void" : "active"))} />) },
      { key: "extra", label: t.details, render: (r) => [
        r.version ? `${t.version} ${r.version}` : null,
        r.capacity_per_day ? `${t.capacityPerDay}: ${r.capacity_per_day}` : null,
        r.capacity_hours_per_day
          ? `${t.capacityHours}: ${r.capacity_hours_per_day}` : null,
        r.capacity_per_hour
          ? `${t.capacityPerHour}: ${r.capacity_per_hour}` : null,
        r.lead_time_days !== undefined && r.lead_time_days !== null
          ? `${t.leadTime}: ${r.lead_time_days}` : null,
        r.operations ? `${t.operations}: ${r.operations.length}` : null,
        r.location || null,
      ].filter(Boolean).join(" · ") || "—" },
      { key: "actions", label: t.actions, render: (r) => (
        <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {toggle(r)}
          {masterResource === "machines" && canWriteMaster && (
            <select aria-label={t.status} value={r.status} disabled={busy}
              onChange={(e) => run(() => updateManufacturing(
                company.id, "machines", r.id, { status: e.target.value }))}>
              {["active", "maintenance", "broken", "retired"].map((s) => (
                <option key={s} value={s}>{humanize(s)}</option>))}
            </select>)}
          {masterResource === "routings" && canActivate
            && r.status === "draft" && (
            <button type="button" disabled={busy} onClick={() => run(() =>
              manufacturingVersionAction(company.id, "routings", r.id, "activate"))}>
              {t.activate}</button>)}
          {masterResource === "routings" && canActivate
            && r.status !== "obsolete" && (
            <button type="button" disabled={busy} onClick={() => run(() =>
              manufacturingVersionAction(company.id, "routings", r.id, "obsolete"))}>
              {t.obsolete}</button>)}
        </span>) },
    ];
    return (
      <DataTable t={t} rows={masterRows} columns={columns}
        searchKeys={["code", "name", "status",
          (r) => itemName(r.item_id)]} />
    );
  }

  // ---------------------------------------------------------- BOMs
  const [bomStatus, setBomStatus] = useState("");
  const [bomForm, setBomForm] = useState(null);
  const [bomDetail, setBomDetail] = useState(null);
  const [bomCost, setBomCost] = useState(null);
  const [costQty, setCostQty] = useState("1");

  function startBom(source) {
    setBomForm(source ? {
      item_id: source.item_id, routing_id: source.routing_id || "",
      version: String((source.version || 0) + 1), name: source.name,
      effective_from: today(), effective_to: "",
      output_quantity: source.output_quantity,
      output_unit: source.output_unit, scrap_percent: source.scrap_percent,
      lines: (source.lines || []).map((line) => ({
        component_item_id: line.component_item_id,
        quantity: line.quantity, unit: line.unit,
        scrap_allowance_percent: line.scrap_allowance_percent,
        is_optional: line.is_optional,
      })),
    } : {
      item_id: "", routing_id: "", version: "1", name: "",
      effective_from: today(), effective_to: "", output_quantity: "1",
      output_unit: "", scrap_percent: "0",
      lines: [{ component_item_id: "", quantity: "1", unit: "" }],
    });
  }

  function submitBom(event) {
    event.preventDefault();
    const payload = clean({
      ...bomForm, version: Number(bomForm.version),
      lines: bomForm.lines.map((line) => clean({
        component_item_id: line.component_item_id,
        quantity: line.quantity, unit: line.unit,
        scrap_allowance_percent: line.scrap_allowance_percent || "0",
        is_optional: Boolean(line.is_optional),
      })),
    });
    run(async () => {
      await createManufacturing(company.id, "boms", payload);
      setBomForm(null);
    });
  }

  async function showBomCost(bom) {
    setBusy(true); setError("");
    try {
      setBomCost(await getBomEstimatedCost(company.id, bom.id, costQty || 1));
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }

  function bomsTab() {
    const rows = bomStatus
      ? data.boms.filter((b) => b.status === bomStatus) : data.boms;
    return (
      <div style={{ display: "grid", gap: 16 }}>
        <div style={formStyle}>
          <Field label={t.status}>
            <select value={bomStatus} onChange={(e) => setBomStatus(e.target.value)}>
              <option value="">{t.all}</option>
              {["draft", "active", "obsolete"].map((s) => (
                <option key={s} value={s}>{humanize(s)}</option>))}
            </select>
          </Field>
          {canWriteMaster && !bomForm && (
            <button type="button" onClick={() => startBom(null)}>{t.create}</button>)}
        </div>
        {bomForm && canWriteMaster && (
          <form onSubmit={submitBom} style={{ ...cardStyle }}>
            <div style={formStyle}>
              <Field label={t.item}>
                <select required value={bomForm.item_id}
                  onChange={(e) => setBomForm({ ...bomForm, item_id: e.target.value })}>
                  <option value="">{t.choose}</option>
                  {selectOptions(data.items, (x) => `${x.sku} — ${x.name}`)}
                </select>
              </Field>
              <Field label={t.routing}>
                <select value={bomForm.routing_id}
                  onChange={(e) => setBomForm({ ...bomForm, routing_id: e.target.value })}>
                  <option value="">{t.choose}</option>
                  {selectOptions(data.routings.filter(
                    (r) => !bomForm.item_id || r.item_id === bomForm.item_id),
                  (x) => `${x.name} v${x.version} (${x.status})`)}
                </select>
              </Field>
              {[["name", t.name, "text", true], ["version", t.version, "number", true],
                ["effective_from", t.effectiveFrom, "date", true],
                ["effective_to", t.effectiveTo, "date", false],
                ["output_quantity", t.outputQty, "number", true],
                ["output_unit", t.outputUnit, "text", true],
                ["scrap_percent", t.scrap, "number", false]].map(
                ([key, label, type, required]) => (
                  <Field key={key} label={label}>
                    <input type={type} required={required} step="any"
                      value={bomForm[key] || ""}
                      onChange={(e) => setBomForm({ ...bomForm, [key]: e.target.value })} />
                  </Field>))}
            </div>
            <strong>{t.linesCount}</strong>
            {bomForm.lines.map((line, index) => {
              const setLine = (patch) => setBomForm({ ...bomForm,
                lines: bomForm.lines.map((l, i) => (i === index ? { ...l, ...patch } : l)) });
              return (
                <div key={index} style={formStyle}>
                  <Field label={t.component}>
                    <select required value={line.component_item_id}
                      onChange={(e) => setLine({ component_item_id: e.target.value })}>
                      <option value="">{t.choose}</option>
                      {selectOptions(data.items, (x) => `${x.sku} — ${x.name}`)}
                    </select>
                  </Field>
                  <Field label={t.quantity}>
                    <input type="number" step="any" required value={line.quantity}
                      onChange={(e) => setLine({ quantity: e.target.value })} />
                  </Field>
                  <Field label={t.unit}>
                    <input required value={line.unit}
                      onChange={(e) => setLine({ unit: e.target.value })} />
                  </Field>
                  <Field label={t.scrap}>
                    <input type="number" step="any"
                      value={line.scrap_allowance_percent || ""}
                      onChange={(e) => setLine({ scrap_allowance_percent: e.target.value })} />
                  </Field>
                  <label>
                    <input type="checkbox" checked={Boolean(line.is_optional)}
                      onChange={(e) => setLine({ is_optional: e.target.checked })} />
                    {" "}{t.optional}
                  </label>
                  {bomForm.lines.length > 1 && (
                    <button type="button" onClick={() => setBomForm({ ...bomForm,
                      lines: bomForm.lines.filter((_, i) => i !== index) })}>
                      {t.remove}</button>)}
                </div>
              );
            })}
            <div style={{ display: "flex", gap: 8 }}>
              <button type="button" onClick={() => setBomForm({ ...bomForm,
                lines: [...bomForm.lines,
                  { component_item_id: "", quantity: "1", unit: "" }] })}>
                {t.addLine}</button>
              <button type="submit" disabled={busy}>{t.create}</button>
              <button type="button" onClick={() => setBomForm(null)}>{t.close}</button>
            </div>
          </form>
        )}
        <DataTable t={t} rows={rows}
          searchKeys={["name", "status", (b) => itemName(b.item_id)]}
          columns={[
            { key: "item", label: t.item, render: (b) => itemName(b.item_id) },
            { key: "name", label: t.name },
            { key: "version", label: t.version },
            { key: "status", label: t.status, render: (b) => (
              <Badge value={b.status} tone={statusTone(b.status)} />) },
            { key: "output", label: t.outputQty,
              render: (b) => `${b.output_quantity} ${b.output_unit}` },
            { key: "effective", label: t.effectiveFrom,
              render: (b) => `${fmtDate(b.effective_from)} → ${fmtDate(b.effective_to)}` },
            { key: "lines", label: t.linesCount,
              render: (b) => (b.lines || []).length },
            { key: "actions", label: t.actions, render: (b) => (
              <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <button type="button" onClick={() => {
                  setBomDetail(bomDetail?.id === b.id ? null : b);
                  setBomCost(null);
                }}>{t.details}</button>
                {canWriteMaster && (
                  <button type="button" onClick={() => startBom(b)}>
                    {t.newVersion}</button>)}
                {canActivate && b.status === "draft" && (
                  <button type="button" disabled={busy} onClick={() => run(() =>
                    manufacturingVersionAction(company.id, "boms", b.id, "activate"))}>
                    {t.activate}</button>)}
                {canActivate && b.status !== "obsolete" && (
                  <button type="button" disabled={busy} onClick={() => run(() =>
                    manufacturingVersionAction(company.id, "boms", b.id, "obsolete"))}>
                    {t.obsolete}</button>)}
              </span>) },
          ]} />
        {bomDetail && (
          <div style={cardStyle}>
            <h3 style={{ margin: 0 }}>{bomDetail.name} · {t.version} {bomDetail.version}</h3>
            <DataTable t={t} rows={bomDetail.lines || []} pageSize={20}
              columns={[
                { key: "component", label: t.component,
                  render: (l) => itemName(l.component_item_id) },
                { key: "quantity", label: t.quantity,
                  render: (l) => `${l.quantity} ${l.unit}` },
                { key: "scrap", label: t.scrap,
                  render: (l) => l.scrap_allowance_percent },
                { key: "optional", label: t.optional,
                  render: (l) => (l.is_optional ? t.yes : t.no) },
                { key: "alternatives", label: t.details,
                  render: (l) => (l.alternatives || []).map(
                    (a) => itemName(a.alternative_item_id)).join(", ") || "—" },
              ]} />
            {canViewCost ? (
              <div style={{ display: "grid", gap: 8 }}>
                <div style={formStyle}>
                  <Field label={t.quantity}>
                    <input type="number" step="any" min="0" value={costQty}
                      onChange={(e) => setCostQty(e.target.value)} />
                  </Field>
                  <button type="button" disabled={busy}
                    onClick={() => showBomCost(bomDetail)}>
                    {t.estimatedCost}</button>
                </div>
                {bomCost && bomCost.bom_id === bomDetail.id && (
                  <>
                    <KeyValues entries={[
                      [t.materialCost, `${bomCost.material_cost} ${bomCost.currency}`],
                      [t.operationCost, `${bomCost.operation_cost} ${bomCost.currency}`],
                      [t.totalCost, `${bomCost.total_cost} ${bomCost.currency}`],
                      [t.unitCost, `${bomCost.unit_cost} ${bomCost.currency}`],
                    ]} />
                    {!bomCost.cost_complete && (
                      <div role="alert">{t.costIncomplete} (
                        {(bomCost.missing_cost_items || []).map(itemName).join(", ")})</div>)}
                  </>
                )}
              </div>
            ) : <p style={{ margin: 0, opacity: 0.75 }}>{t.costRestricted}</p>}
          </div>
        )}
      </div>
    );
  }

  // ---------------------------------------------------------- orders
  const [orderStatus, setOrderStatus] = useState("");
  const [overdueOnly, setOverdueOnly] = useState(false);
  const [orderForm, setOrderForm] = useState(null);

  function submitOrder(event) {
    event.preventDefault();
    const payload = clean({
      ...orderForm,
      priority: Number(orderForm.priority || 0),
      overhead_percent: canViewCost ? (orderForm.overhead_percent || "0") : "0",
    });
    run(async () => {
      const created = await createProductionOrder(company.id, payload);
      setOrderForm(null);
      if (created?.id) setSelectedOrderId(created.id);
    });
  }

  function ordersTab() {
    let rows = data.orders;
    if (orderStatus) rows = rows.filter((o) => o.status === orderStatus);
    if (overdueOnly) rows = rows.filter((o) => o.is_overdue);
    const activeBoms = data.boms.filter((b) => b.status === "active"
      && (!orderForm?.item_id || b.item_id === orderForm.item_id));
    return (
      <div style={{ display: "grid", gap: 16 }}>
        <div style={formStyle}>
          <Field label={t.status}>
            <select value={orderStatus}
              onChange={(e) => setOrderStatus(e.target.value)}>
              <option value="">{t.all}</option>
              {PRODUCTION_ORDER_STATUSES.map((s) => (
                <option key={s} value={s}>{humanize(s)}</option>))}
            </select>
          </Field>
          <label>
            <input type="checkbox" checked={overdueOnly}
              onChange={(e) => setOverdueOnly(e.target.checked)} />
            {" "}{t.overdueOnly}
          </label>
          {canPlan && !orderForm && (
            <button type="button" onClick={() => setOrderForm({
              order_number: `PO-${Date.now().toString().slice(-8)}`,
              item_id: "", bom_id: "", routing_id: "", factory_id: "",
              production_line_id: "", work_center_id: "",
              source_warehouse_id: "", destination_warehouse_id: "",
              planned_quantity: "1", planned_start_date: today(),
              due_date: "", priority: "0", overhead_percent: "0",
            })}>{t.create}</button>)}
        </div>
        {orderForm && canPlan && (
          <form onSubmit={submitOrder} style={formStyle}>
            {[["order_number", t.number, "text", true],
              ["planned_quantity", t.plannedQty, "number", true],
              ["planned_start_date", t.plannedStart, "date", false],
              ["due_date", t.dueDate, "date", false],
              ["priority", t.priority, "number", false]].map(
              ([key, label, type, required]) => (
                <Field key={key} label={label}>
                  <input type={type} required={required} step="any"
                    value={orderForm[key] || ""}
                    onChange={(e) => setOrderForm({ ...orderForm, [key]: e.target.value })} />
                </Field>))}
            {canViewCost && (
              <Field label="Overhead %">
                <input type="number" step="any" value={orderForm.overhead_percent}
                  onChange={(e) => setOrderForm({
                    ...orderForm, overhead_percent: e.target.value })} />
              </Field>)}
            {[
              ["item_id", t.item, data.items, (x) => `${x.sku} — ${x.name}`, true],
              ["bom_id", t.bom, activeBoms,
                (x) => `${x.name} v${x.version}`, false],
              ["routing_id", t.routing, data.routings.filter(
                (r) => r.status === "active"
                  && (!orderForm.item_id || r.item_id === orderForm.item_id)),
                (x) => `${x.name} v${x.version}`, false],
              ["factory_id", t.factory, data.factories,
                (x) => `${x.code} — ${x.name}`, false],
              ["production_line_id", t.line, data.lines,
                (x) => `${x.code} — ${x.name}`, false],
              ["work_center_id", t.workCenter, data.workCenters,
                (x) => `${x.code} — ${x.name}`, false],
              ["source_warehouse_id", t.sourceWarehouse, data.warehouses,
                (x) => `${x.warehouse_code} — ${x.name}`, true],
              ["destination_warehouse_id", t.destWarehouse, data.warehouses,
                (x) => `${x.warehouse_code} — ${x.name}`, false],
            ].map(([key, label, options, render, required]) => (
              <Field key={key} label={label}>
                <select required={required} value={orderForm[key] || ""}
                  onChange={(e) => setOrderForm({ ...orderForm, [key]: e.target.value })}>
                  <option value="">{t.choose}</option>
                  {selectOptions(options, render)}
                </select>
              </Field>
            ))}
            <button type="submit" disabled={busy}>{t.create}</button>
            <button type="button" onClick={() => setOrderForm(null)}>{t.close}</button>
          </form>
        )}
        {orderTable(rows)}
        {selectedOrderId && (
          <ManufacturingOrderDetail
            key={selectedOrderId} company={company} language={language}
            userRole={userRole} orderId={selectedOrderId}
            items={data.items} warehouses={data.warehouses}
            onChanged={load} onClose={() => setSelectedOrderId("")} />
        )}
      </div>
    );
  }

  // ---------------------------------------------------------- automation
  const [configForm, setConfigForm] = useState(null);
  useEffect(() => {
    if (data.automation) {
      setConfigForm({
        enabled: Boolean(data.automation.enabled),
        trigger_status: data.automation.trigger_status || "confirmed",
        auto_create_demand: data.automation.auto_create_demand !== false,
        auto_create_production_order:
          data.automation.auto_create_production_order !== false,
        auto_approve_production_order:
          Boolean(data.automation.auto_approve_production_order),
        manual_release_approval:
          data.automation.manual_release_approval !== false,
        consolidation_enabled: data.automation.consolidation_enabled !== false,
        default_priority: data.automation.default_priority ?? 0,
        minimum_quantity: data.automation.minimum_quantity || "",
        batch_size: data.automation.batch_size || "",
        production_lead_time_days:
          data.automation.production_lead_time_days ?? 0,
        procurement_lead_time_days:
          data.automation.procurement_lead_time_days ?? 0,
        delivery_buffer_days: data.automation.delivery_buffer_days ?? 0,
        default_source_warehouse_id:
          data.automation.default_source_warehouse_id || "",
        default_destination_warehouse_id:
          data.automation.default_destination_warehouse_id || "",
        default_factory_id: data.automation.default_factory_id || "",
        default_production_line_id:
          data.automation.default_production_line_id || "",
      });
    }
  }, [data.automation]);

  function automationTab() {
    const f = configForm || {};
    const set = (patch) => setConfigForm({ ...f, ...patch });
    const check = (key, label) => (
      <label key={key}>
        <input type="checkbox" disabled={!canProcess} checked={Boolean(f[key])}
          onChange={(e) => set({ [key]: e.target.checked })} /> {label}
      </label>
    );
    return (
      <div style={{ display: "grid", gap: 16 }}>
        <div style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.automation}</h3>
          {data.automation && !data.automation.configured && (
            <p style={{ margin: 0 }}>{t.notConfigured}</p>)}
          <div style={formStyle}>
            {check("enabled", t.enabled)}
            <Field label={t.trigger}>
              <select disabled={!canProcess} value={f.trigger_status || "confirmed"}
                onChange={(e) => set({ trigger_status: e.target.value })}>
                {["confirmed", "approved", "both"].map((s) => (
                  <option key={s} value={s}>{humanize(s)}</option>))}
              </select>
            </Field>
            {check("auto_create_demand", t.autoDemand)}
            {check("auto_create_production_order", t.autoOrder)}
            {check("auto_approve_production_order", t.autoApprove)}
            {check("manual_release_approval", t.manualRelease)}
            {check("consolidation_enabled", t.consolidation)}
            {[["default_priority", t.defaultPriority],
              ["minimum_quantity", t.quantity],
              ["batch_size", t.batchQty],
              ["production_lead_time_days", t.productionLead],
              ["procurement_lead_time_days", t.procurementLead],
              ["delivery_buffer_days", t.deliveryBuffer]].map(([key, label]) => (
              <Field key={key} label={label}>
                <input type="number" disabled={!canProcess} value={f[key] ?? ""}
                  onChange={(e) => set({ [key]: e.target.value })} />
              </Field>))}
            {[
              ["default_source_warehouse_id", t.sourceWarehouse, data.warehouses,
                (x) => `${x.warehouse_code} — ${x.name}`],
              ["default_destination_warehouse_id", t.destWarehouse,
                data.warehouses, (x) => `${x.warehouse_code} — ${x.name}`],
              ["default_factory_id", t.factory, data.factories,
                (x) => `${x.code} — ${x.name}`],
              ["default_production_line_id", t.line, data.lines,
                (x) => `${x.code} — ${x.name}`],
            ].map(([key, label, options, render]) => (
              <Field key={key} label={label}>
                <select disabled={!canProcess} value={f[key] || ""}
                  onChange={(e) => set({ [key]: e.target.value })}>
                  <option value="">{t.choose}</option>
                  {selectOptions(options, render)}
                </select>
              </Field>
            ))}
            {canProcess && (
              <button type="button" disabled={busy} onClick={() => run(() =>
                saveAutomationConfig(company.id, clean({
                  ...f,
                  default_priority: Number(f.default_priority || 0),
                  production_lead_time_days:
                    Number(f.production_lead_time_days || 0),
                  procurement_lead_time_days:
                    Number(f.procurement_lead_time_days || 0),
                  delivery_buffer_days: Number(f.delivery_buffer_days || 0),
                })))}>{t.saveConfig}</button>)}
          </div>
        </div>
        <div style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.demands}</h3>
          <DataTable t={t} rows={data.demands}
            searchKeys={["status", "outcome", (d) => itemName(d.item_id)]}
            columns={[
              { key: "item", label: t.item, render: (d) => itemName(d.item_id) },
              { key: "status", label: t.status, render: (d) => (
                <><Badge value={d.fulfillment_status || d.status}
                  tone={statusTone(d.fulfillment_status || d.status)} />
                  {d.is_delayed && <> <Badge value={t.overdue} tone="danger" /></>}</>) },
              { key: "outcome", label: t.outcome },
              { key: "required", label: t.requiredQty,
                render: (d) => d.required_quantity },
              { key: "produce", label: t.toProduce,
                render: (d) => d.quantity_to_produce },
              { key: "produced", label: t.produced,
                render: (d) => d.produced_quantity ?? "—" },
              { key: "delivery", label: t.expectedDelivery,
                render: (d) => fmtDate(d.expected_delivery_date) },
              { key: "blocked", label: t.blockedReason,
                render: (d) => d.blocked_reason || "—" },
              { key: "actions", label: t.actions, render: (d) => (
                <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {canProcess && (
                    <button type="button" disabled={busy} onClick={() => run(() =>
                      productionDemandAction(company.id, d.id, "recalculate"))}>
                      {t.recalculate}</button>)}
                  {canActivate && d.change_approval_required && (
                    <button type="button" disabled={busy} onClick={() => run(() =>
                      productionDemandAction(company.id, d.id, "approve-change"))}>
                      {t.approveChange}</button>)}
                </span>) },
            ]} />
        </div>
        <div style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.events}</h3>
          <DataTable t={t} rows={data.events}
            searchKeys={["event_type", "status", "error"]}
            columns={[
              { key: "event_type", label: t.type },
              { key: "status", label: t.status, render: (e) => (
                <Badge value={e.status} tone={statusTone(e.status)} />) },
              { key: "attempts", label: t.attempts },
              { key: "error", label: t.error },
              { key: "actions", label: t.actions, render: (e) => (
                canProcess && e.status !== "processed" ? (
                  <button type="button" disabled={busy} onClick={() => run(() =>
                    retryAutomationEvent(company.id, e.id))}>{t.retry}</button>
                ) : null) },
            ]} />
        </div>
      </div>
    );
  }

  // ---------------------------------------------------------- MRP
  const [mrpForm, setMrpForm] = useState({
    warehouse_id: "", horizon_days: "90", auto_create_purchase_requests: false,
  });
  const [recStatus, setRecStatus] = useState("");
  const [runDetail, setRunDetail] = useState(null);

  function mrpTab() {
    const recs = recStatus
      ? data.recommendations.filter((r) => r.status === recStatus)
      : data.recommendations;
    const recAction = (rec) => {
      if (!canProcess || rec.status === "dismissed") return null;
      const buttons = [];
      if (["purchase_requisition", "shortage"].includes(rec.recommendation_type)
          && rec.status !== "actioned") {
        buttons.push(["create-purchase-request", t.createPurchaseRequest]);
      }
      if (rec.recommendation_type === "production" && rec.status !== "actioned") {
        buttons.push(["create-production-order", t.createProductionOrder]);
      }
      if (rec.recommendation_type === "transfer" && rec.status !== "actioned") {
        buttons.push(["action", t.markActioned]);
      }
      if (rec.status !== "actioned") buttons.push(["dismiss", t.dismiss]);
      return (
        <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {buttons.map(([action, label]) => (
            <button key={action} type="button" disabled={busy}
              onClick={() => run(() => mrpRecommendationAction(
                company.id, rec.id, action))}>{label}</button>))}
        </span>
      );
    };
    return (
      <div style={{ display: "grid", gap: 16 }}>
        {canProcess && (
          <form style={formStyle} onSubmit={(e) => {
            e.preventDefault();
            run(() => createMrpRun(company.id, clean({
              warehouse_id: mrpForm.warehouse_id,
              horizon_days: Number(mrpForm.horizon_days || 90),
              auto_create_purchase_requests:
                mrpForm.auto_create_purchase_requests,
              idempotency_key: `ui-${Date.now()}`,
            })));
          }}>
            <Field label={t.warehouse}>
              <select value={mrpForm.warehouse_id}
                onChange={(e) => setMrpForm({ ...mrpForm, warehouse_id: e.target.value })}>
                <option value="">{t.all}</option>
                {selectOptions(data.warehouses,
                  (x) => `${x.warehouse_code} — ${x.name}`)}
              </select>
            </Field>
            <Field label={t.horizon}>
              <input type="number" min="1" value={mrpForm.horizon_days}
                onChange={(e) => setMrpForm({ ...mrpForm, horizon_days: e.target.value })} />
            </Field>
            <label>
              <input type="checkbox"
                checked={mrpForm.auto_create_purchase_requests}
                onChange={(e) => setMrpForm({
                  ...mrpForm, auto_create_purchase_requests: e.target.checked })} />
              {" "}{t.autoPurchaseRequests}
            </label>
            <button type="submit" disabled={busy}>{t.runMrp}</button>
          </form>
        )}
        <div style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.runs}</h3>
          <DataTable t={t} rows={data.mrpRuns}
            searchKeys={["status"]}
            columns={[
              { key: "created", label: t.date,
                render: (r) => fmtDate(r.created_at) },
              { key: "warehouse", label: t.warehouse,
                render: (r) => warehouseName(r.warehouse_id) },
              { key: "horizon", label: t.horizon,
                render: (r) => r.horizon_days },
              { key: "status", label: t.status, render: (r) => (
                <Badge value={r.status} tone={statusTone(r.status)} />) },
              { key: "summary", label: t.details, render: (r) => (
                r.summary ? Object.entries(r.summary)
                  .map(([k, v]) => `${humanize(k)}: ${v}`).join(" · ") : "—") },
              { key: "actions", label: t.actions, render: (r) => (
                <button type="button" disabled={busy} onClick={async () => {
                  setBusy(true); setError("");
                  try {
                    setRunDetail(await getMrpRun(company.id, r.id));
                  } catch (err) { setError(err.message || t.error); }
                  finally { setBusy(false); }
                }}>{t.details}</button>) },
            ]} />
          {runDetail && (
            <p style={{ margin: 0 }}>
              {t.recommendations}: {(runDetail.recommendations || []).length}
              {" · "}{runDetail.summary
                ? Object.entries(runDetail.summary)
                  .map(([k, v]) => `${humanize(k)}: ${v}`).join(" · ") : ""}
            </p>)}
        </div>
        <div style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.recommendations}</h3>
          <Field label={t.status}>
            <select value={recStatus} onChange={(e) => setRecStatus(e.target.value)}>
              <option value="">{t.all}</option>
              {["pending", "actioned", "dismissed"].map((s) => (
                <option key={s} value={s}>{humanize(s)}</option>))}
            </select>
          </Field>
          <DataTable t={t} rows={recs}
            searchKeys={["recommendation_type", "status",
              (r) => itemName(r.item_id)]}
            columns={[
              { key: "item", label: t.item, render: (r) => itemName(r.item_id) },
              { key: "type", label: t.type,
                render: (r) => humanize(r.recommendation_type) },
              { key: "status", label: t.status, render: (r) => (
                <Badge value={r.status} tone={statusTone(r.status)} />) },
              { key: "net", label: t.netRequirement,
                render: (r) => r.net_requirement },
              { key: "recommended", label: t.recommendedQty,
                render: (r) => r.recommended_quantity },
              { key: "required", label: t.requiredDate,
                render: (r) => fmtDate(r.required_date) },
              { key: "start", label: t.suggestedStart,
                render: (r) => fmtDate(r.suggested_start_date) },
              { key: "warehouse", label: t.warehouse,
                render: (r) => warehouseName(r.warehouse_id) },
              { key: "actions", label: t.actions, render: recAction },
            ]} />
        </div>
      </div>
    );
  }

  // ---------------------------------------------------------- capacity
  const [capacityForm, setCapacityForm] = useState({
    from_date: today(),
    to_date: new Date(Date.now() + 6 * 86400000).toISOString().slice(0, 10),
    work_center_id: "",
  });

  function capacityTab() {
    return (
      <div style={{ display: "grid", gap: 16 }}>
        <form style={formStyle} onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true); setError("");
          try {
            const rows = await getManufacturingCapacity(company.id,
              clean(capacityForm));
            setData((current) => ({ ...current, capacity: rows || [] }));
          } catch (err) { setError(err.message || t.error); }
          finally { setBusy(false); }
        }}>
          <Field label={t.fromDate}>
            <input type="date" value={capacityForm.from_date}
              onChange={(e) => setCapacityForm({
                ...capacityForm, from_date: e.target.value })} />
          </Field>
          <Field label={t.toDate}>
            <input type="date" value={capacityForm.to_date}
              onChange={(e) => setCapacityForm({
                ...capacityForm, to_date: e.target.value })} />
          </Field>
          <Field label={t.workCenter}>
            <select value={capacityForm.work_center_id}
              onChange={(e) => setCapacityForm({
                ...capacityForm, work_center_id: e.target.value })}>
              <option value="">{t.all}</option>
              {selectOptions(data.workCenters, (x) => `${x.code} — ${x.name}`)}
            </select>
          </Field>
          <button type="submit" disabled={busy}>{t.apply}</button>
        </form>
        <DataTable t={t} rows={data.capacity}
          rowKey={(r) => r.work_center_id}
          searchKeys={["code", "name"]}
          columns={[
            { key: "center", label: t.workCenter,
              render: (r) => `${r.code} — ${r.name}` },
            { key: "open", label: t.openOperations,
              render: (r) => r.open_operations },
            { key: "planned", label: t.plannedMinutes,
              render: (r) => r.planned_minutes },
            { key: "actual", label: t.actualMinutes,
              render: (r) => r.actual_minutes },
            { key: "downtime", label: t.downtime,
              render: (r) => r.downtime_minutes },
            { key: "utilization", label: t.utilization, render: (r) => (
              r.utilization_percent === null ? "—" : (
                <span>
                  <span style={{
                    display: "inline-block", width: 90, height: 8,
                    border: "1px solid rgba(127,127,127,.5)",
                    borderRadius: 4, verticalAlign: "middle",
                    marginInlineEnd: 6, overflow: "hidden",
                  }}>
                    <span style={{
                      display: "block", height: "100%",
                      width: `${Math.min(100, Number(r.utilization_percent) || 0)}%`,
                      background: Number(r.utilization_percent) > 100
                        ? "#b3261e" : "#1565c0",
                    }} />
                  </span>
                  {r.utilization_percent}%
                </span>)) },
          ]} />
      </div>
    );
  }

  const tabs = [
    { id: "dashboard", label: t.dashboard },
    { id: "master", label: t.master },
    { id: "boms", label: t.boms },
    { id: "orders", label: t.orders },
    { id: "automation", label: t.automation },
    { id: "mrp", label: t.mrp },
    { id: "capacity", label: t.capacity },
  ];
  const masterTabs = [
    { id: "factories", label: t.factories },
    { id: "production-lines", label: t.lines },
    { id: "work-centers", label: t.workCenters },
    { id: "machines", label: t.machines },
    { id: "product-configs", label: t.configs },
    { id: "routings", label: t.routings },
  ];

  return (
    <section style={{ display: "grid", gap: 16, padding: 16 }}>
      <header>
        <h2 style={{ margin: 0 }}>{t.title}</h2>
        <p style={{ margin: "4px 0 0" }}>{t.subtitle}</p>
      </header>
      {error && <div role="alert">{error}</div>}
      {notice && <div role="status">{notice}</div>}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <Tabs tabs={tabs} active={tab} onChange={setTab} />
        <button type="button" disabled={busy || loading} onClick={load}>
          {t.refresh}</button>
      </div>
      {loading ? <p role="status">{t.loading}</p> : (
        <>
          {tab === "dashboard" && dashboard()}
          {tab === "master" && (
            <div style={{ display: "grid", gap: 16 }}>
              <Tabs tabs={masterTabs} active={masterResource}
                onChange={(id) => { setMasterResource(id); setMasterForm({}); }} />
              {masterFormFields()}
              {masterTable()}
            </div>
          )}
          {tab === "boms" && bomsTab()}
          {tab === "orders" && ordersTab()}
          {tab === "automation" && automationTab()}
          {tab === "mrp" && mrpTab()}
          {tab === "capacity" && capacityTab()}
        </>
      )}
    </section>
  );
}
