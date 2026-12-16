import React, { useCallback, useEffect, useState } from "react";
import {
  getFixedAssets, createFixedAsset, runDepreciation,
  getPayablesReceivables, getSupplierAdvancesOutstanding,
  getFixedAssetMaintenance, createFixedAssetMaintenance,
  getFixedAssetDocuments, createFixedAssetDocument, getFixedAssetUsage, createFixedAssetUsage,
  fixedAssetAction, getProjectsDashboard, getFixedAssetEvents, getTelematicsProviders, getUpcomingFixedAssetMaintenance, getFixedAssetOperators,
} from "./services/api";

// Enterprise batch 5 (minimal): fixed-asset register (cost,
// accumulated depreciation, NBV), monthly depreciation run, unified
// payables/receivables with aging buckets, and outstanding supplier
// advances. Journals prepared here are drafts posted in General
// Ledger by finance roles.
const labels = {
  ar: {
    title: "الأصول الثابتة والذمم", subtitle: "سجل الأصول والإهلاك والدفعات المقدمة والذمم الدائنة والمدينة",
    code: "الرمز", name: "الاسم", category: "الفئة", cost: "التكلفة",
    accumulated: "الإهلاك المتراكم", nbv: "القيمة الدفترية", status: "الحالة",
    location: "الموقع", create: "تسجيل أصل", refresh: "تحديث",
    depreciate: "تشغيل إهلاك الشهر", empty: "لا توجد أصول بعد",
    payables: "الذمم الدائنة والمدينة", advances: "دفعات الموردين المقدمة المستحقة",
    party: "الطرف", invoice: "الفاتورة", due: "الاستحقاق", bucket: "الفئة العمرية",
    outstanding: "المتبقي", direction: "الاتجاه", error: "تعذر تنفيذ العملية",
    acquisition: "تاريخ الاقتناء", life: "العمر (شهر)", residual: "القيمة المتبقية",
    currency: "العملة", note: "قيود الإهلاك مسودات تُرحّل من دفتر الأستاذ العام",
    maintenance: "الصيانة", fuelUsage: "الوقود وساعات المحرك", engineStart: "قراءة العداد قبل التشغيل", engineEnd: "قراءة العداد بعد التشغيل", engineHours: "ساعات التشغيل", fuelQuantity: "كمية الوقود (لتر)", fuelUnitPrice: "سعر اللتر", fuelTotal: "تكلفة الوقود", totalEngineHours: "إجمالي ساعات التشغيل", totalFuelQuantity: "إجمالي الوقود (لتر)", totalFuelCost: "إجمالي تكلفة الوقود", usageSummaryScope: "المجاميع محسوبة من آخر 500 سجل محمّل", projectExpenseStatus: "حالة مصروف المشروع", draft: "مسودة", submitted: "مرسل للموافقة", approved: "معتمد", rejected: "مرفوض", pending_post: "بانتظار الترحيل", posted: "مُرحّل", void: "ملغى", source: "مصدر القراءة", manual: "يدوي", device: "جهاز", usageDate: "تاريخ التشغيل", saveUsage: "حفظ سجل التشغيل", noUsage: "لا توجد سجلات تشغيل", selectAsset: "إدارة المعدة", maintenanceDate: "تاريخ الصيانة", description: "وصف العمل", maintenanceCost: "التكلفة", nextDue: "موعد الصيانة القادمة", saveMaintenance: "تسجيل الصيانة", noMaintenance: "لا توجد سجلات صيانة", telemetry: "التتبع والاتصال", telemetryPending: "لا يوجد جهاز تتبع متصل حالياً. يمكن ربط مزود GPS بعد إعداد بياناته واعتماد موصله.", close: "إغلاق", telemetryStatus: "حالة الاتصال", adapterStatus: "طبقة الموصلات جاهزة؛ لا يوجد مزود فعلي مسجل", liveUnavailable: "التتبع المباشر غير متاح حتى ربط جهاز ومزود معتمد", telemetrySource: "مصدر البيانات: لا توجد قراءات أجهزة حالية", documents: "مستندات الأصل", events: "سجل حركة المعدة", noEvents: "لا توجد حركات مسجلة", from: "من", to: "إلى", eventReason: "السبب", assignment: "تخصيص المعدة للمشروع", project: "المشروع", transferLocation: "الموقع الجديد", transferDate: "تاريخ النقل", transferReason: "سبب النقل", assignEquipment: "حفظ التخصيص", noProjects: "لا توجد مشاريع متاحة", operator: "المشغل المسؤول", noOperators: "لا يوجد مشغلون متاحون", selectOperator: "اختر المشغل", selectProject: "اختر المشروع", documentType: "نوع المستند", documentTitle: "عنوان المستند", documentReference: "مرجع المستند أو رابطه", addDocument: "إضافة مستند", noDocuments: "لا توجد مستندات مسجلة", totalAssets: "إجمالي الأصول والمعدات", assignedAssets: "معدات مرتبطة بمشاريع", locatedAssets: "معدات لها موقع مسجل", upcomingMaintenance: "الصيانة المجدولة القادمة", dueState: "حالة الاستحقاق", overdue: "متأخرة", upcoming: "قادمة", maintenanceStatus: "حالة الصيانة", scheduled: "مجدولة", completed: "مكتملة", cancelled: "ملغاة",
  },
  en: {
    title: "Fixed assets & payables", subtitle: "Asset register, depreciation, supplier advances and unified payables/receivables",
    code: "Code", name: "Name", category: "Category", cost: "Cost",
    accumulated: "Accumulated depreciation", nbv: "Net book value", status: "Status",
    location: "Location", create: "Register asset", refresh: "Refresh",
    depreciate: "Run monthly depreciation", empty: "No assets yet",
    payables: "Payables & receivables", advances: "Outstanding supplier advances",
    party: "Party", invoice: "Invoice", due: "Due date", bucket: "Aging bucket",
    outstanding: "Outstanding", direction: "Direction", error: "Could not complete the operation",
    acquisition: "Acquisition date", life: "Life (months)", residual: "Residual value",
    currency: "Currency", note: "Depreciation journals are drafts posted in General Ledger",
    maintenance: "Maintenance", fuelUsage: "Fuel & engine hours", engineStart: "Engine meter start", engineEnd: "Engine meter end", engineHours: "Engine hours", fuelQuantity: "Fuel quantity (L)", fuelUnitPrice: "Price per litre", fuelTotal: "Fuel cost", totalEngineHours: "Total engine hours", totalFuelQuantity: "Total fuel (L)", totalFuelCost: "Total fuel cost", usageSummaryScope: "Totals are based on the latest 500 loaded records", projectExpenseStatus: "Project expense approval", draft: "Draft", submitted: "Submitted", approved: "Approved", rejected: "Rejected", pending_post: "Pending posting", posted: "Posted", void: "Voided", source: "Reading source", manual: "Manual", device: "Device", usageDate: "Usage date", saveUsage: "Save usage record", noUsage: "No usage records", selectAsset: "Manage equipment", maintenanceDate: "Maintenance date", description: "Work description", maintenanceCost: "Cost", nextDue: "Next due date", saveMaintenance: "Record maintenance", noMaintenance: "No maintenance records", telemetry: "Tracking & connectivity", telemetryPending: "No tracking device is connected. A GPS provider can be connected after its credentials and supported adapter are configured.", close: "Close", telemetryStatus: "Connection status", adapterStatus: "Adapter framework is available; no live provider adapter is registered", liveUnavailable: "Live tracking is unavailable until a real device and provider are connected", telemetrySource: "Data source: no current device readings", documents: "Asset documents", events: "Equipment movement history", noEvents: "No movement history recorded", from: "From", to: "To", eventReason: "Reason", assignment: "Assign equipment to project", project: "Project", transferLocation: "New location", transferDate: "Transfer date", transferReason: "Transfer reason", assignEquipment: "Save assignment", noProjects: "No projects available", operator: "Responsible operator", noOperators: "No eligible operators", selectOperator: "Select operator", selectProject: "Select project", documentType: "Document type", documentTitle: "Document title", documentReference: "Document reference or URL", addDocument: "Add document", noDocuments: "No documents recorded", totalAssets: "Total assets & equipment", assignedAssets: "Equipment assigned to projects", locatedAssets: "Equipment with a recorded location", upcomingMaintenance: "Upcoming scheduled maintenance", dueState: "Due status", overdue: "Overdue", upcoming: "Upcoming", maintenanceStatus: "Maintenance status", scheduled: "Scheduled", completed: "Completed", cancelled: "Cancelled",
  },
  fr: {
    title: "Immobilisations et dettes", subtitle: "Registre des actifs, amortissement, avances fournisseurs et dettes/créances unifiées",
    code: "Code", name: "Nom", category: "Catégorie", cost: "Coût",
    accumulated: "Amortissement cumulé", nbv: "Valeur nette comptable", status: "Statut",
    location: "Emplacement", create: "Enregistrer un actif", refresh: "Actualiser",
    depreciate: "Lancer l'amortissement mensuel", empty: "Aucun actif",
    payables: "Dettes et créances", advances: "Avances fournisseurs en cours",
    party: "Tiers", invoice: "Facture", due: "Échéance", bucket: "Tranche d'âge",
    outstanding: "En cours", direction: "Direction", error: "Opération impossible",
    acquisition: "Date d'acquisition", life: "Durée (mois)", residual: "Valeur résiduelle",
    currency: "Devise", note: "Les écritures d'amortissement sont des brouillons validés dans le grand livre",
    maintenance: "Maintenance", fuelUsage: "Carburant et heures moteur", engineStart: "Compteur moteur initial", engineEnd: "Compteur moteur final", engineHours: "Heures moteur", fuelQuantity: "Quantité de carburant (L)", fuelUnitPrice: "Prix par litre", fuelTotal: "Coût du carburant", totalEngineHours: "Total des heures moteur", totalFuelQuantity: "Carburant total (L)", totalFuelCost: "Coût total du carburant", usageSummaryScope: "Totaux calculés sur les 500 derniers relevés chargés", projectExpenseStatus: "Approbation de la dépense projet", draft: "Brouillon", submitted: "Soumis", approved: "Approuvé", rejected: "Rejeté", pending_post: "En attente de comptabilisation", posted: "Comptabilisé", void: "Annulé", source: "Source de mesure", manual: "Manuel", device: "Appareil", usageDate: "Date d’utilisation", saveUsage: "Enregistrer l’utilisation", noUsage: "Aucun relevé d’utilisation", selectAsset: "Gérer l’équipement", maintenanceDate: "Date de maintenance", description: "Description des travaux", maintenanceCost: "Coût", nextDue: "Prochaine échéance", saveMaintenance: "Enregistrer la maintenance", noMaintenance: "Aucun historique de maintenance", telemetry: "Suivi et connectivité", telemetryPending: "Aucun traceur connecté. Un fournisseur GPS pourra être connecté après configuration de ses identifiants et d’un adaptateur compatible.", close: "Fermer", telemetryStatus: "État de connexion", adapterStatus: "La couche d’adaptateurs est prête ; aucun fournisseur réel n’est enregistré", liveUnavailable: "Le suivi en direct est indisponible tant qu’un appareil et un fournisseur réels ne sont pas connectés", telemetrySource: "Source des données : aucune mesure d’appareil actuelle", documents: "Documents de l’actif", events: "Historique des mouvements", noEvents: "Aucun mouvement enregistré", from: "De", to: "Vers", eventReason: "Motif", assignment: "Affecter l’équipement au projet", project: "Projet", transferLocation: "Nouvel emplacement", transferDate: "Date du transfert", transferReason: "Motif du transfert", assignEquipment: "Enregistrer l’affectation", noProjects: "Aucun projet disponible", operator: "Opérateur responsable", noOperators: "Aucun opérateur admissible", selectOperator: "Sélectionner un opérateur", selectProject: "Sélectionner un projet", documentType: "Type de document", documentTitle: "Titre du document", documentReference: "Référence ou URL du document", addDocument: "Ajouter un document", noDocuments: "Aucun document enregistré", totalAssets: "Total des actifs et équipements", assignedAssets: "Équipements affectés à des projets", locatedAssets: "Équipements avec emplacement enregistré", upcomingMaintenance: "Maintenance programmée à venir", dueState: "État d’échéance", overdue: "En retard", upcoming: "À venir", maintenanceStatus: "État de maintenance", scheduled: "Planifiée", completed: "Terminée", cancelled: "Annulée",
  },
};

const WRITE_ROLES = ["company_admin", "finance_manager", "accounts_manager"];
const USAGE_WRITE_ROLES = [...WRITE_ROLES, "project_engineer", "project_manager"];

export default function FixedAssetsWorkspace({ company, language = "en", userRole }) {
  const t = labels[language] || labels.en;
  const [assets, setAssets] = useState([]);
  const [upcomingMaintenance, setUpcomingMaintenance] = useState([]);
  const [projects, setProjects] = useState([]);
  const [operators, setOperators] = useState([]);
  const [assignmentForm, setAssignmentForm] = useState({ to_project_id: "", to_location: "", to_responsible_membership_id: "", transfer_date: new Date().toISOString().slice(0, 10), reason: "" });
  const [payables, setPayables] = useState([]);
  const [advances, setAdvances] = useState([]);
  const [selectedAsset, setSelectedAsset] = useState(null);
  const [maintenanceRows, setMaintenanceRows] = useState([]);
  const [usageRows, setUsageRows] = useState([]);
  const [usageForm, setUsageForm] = useState({ usage_date: new Date().toISOString().slice(0, 10), engine_hours_start: "", engine_hours_end: "", fuel_quantity: "", fuel_unit_price: "", notes: "" });
  const [assetDocuments, setAssetDocuments] = useState([]);
  const [assetEvents, setAssetEvents] = useState([]);
  const [telematicsStatus, setTelematicsStatus] = useState(null);
  const [documentForm, setDocumentForm] = useState({ document_type: "warranty", title: "", reference: "" });
  const [maintenanceForm, setMaintenanceForm] = useState({ maintenance_date: new Date().toISOString().slice(0, 10), description: "", cost: "0", status: "completed", next_due_date: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [form, setForm] = useState({
    asset_code: "", name: "", category: "", acquisition_date: "",
    acquisition_cost: "", currency: company?.currency || "AED",
    useful_life_months: "60", residual_value: "0", location: "",
  });

  const refresh = useCallback(async () => {
    if (!company?.id) return;
    setBusy(true); setError("");
    try {
      const [assetData, payableData, advanceData, projectData, maintenanceData, operatorData] = await Promise.all([
        getFixedAssets(company.id),
        getPayablesReceivables(company.id).catch(() => ({ items: [] })),
        getSupplierAdvancesOutstanding(company.id).catch(() => ({ advances: [] })),
        getProjectsDashboard(company.id).catch(() => ({ projects: [] })),
        getUpcomingFixedAssetMaintenance(company.id).catch(() => []),
        getFixedAssetOperators(company.id).catch(() => []),
      ]);
      setAssets(assetData?.assets || []);
      setPayables(payableData?.items || []);
      setAdvances(advanceData?.advances || []);
      setProjects(Array.isArray(projectData?.projects) ? projectData.projects : []);
      setUpcomingMaintenance(Array.isArray(maintenanceData) ? maintenanceData : []);
      setOperators(Array.isArray(operatorData) ? operatorData : []);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }, [company?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { refresh(); }, [refresh]);

  useEffect(() => {
    let active = true;
    if (!company?.id || !selectedAsset?.id) { setMaintenanceRows([]); setUsageRows([]); setAssetDocuments([]); setAssetEvents([]); setTelematicsStatus(null); return undefined; }
    Promise.all([
      getFixedAssetMaintenance(company.id, selectedAsset.id),
      getFixedAssetUsage(company.id, selectedAsset.id),
      getFixedAssetDocuments(company.id, selectedAsset.id),
      getFixedAssetEvents(company.id, selectedAsset.id),
      getTelematicsProviders(company.id),
    ])
      .then(([maintenance, usage, documents, events, telemetry]) => {
        if (!active) return;
        setMaintenanceRows(Array.isArray(maintenance) ? maintenance : []);
        setUsageRows(Array.isArray(usage) ? usage : []);
        setAssetDocuments(Array.isArray(documents) ? documents : []);
        setAssetEvents(Array.isArray(events) ? events : []);
        setTelematicsStatus(telemetry && typeof telemetry === "object" ? telemetry : null);
      })
      .catch((err) => { if (active) setError(err.message || t.error); });
    return () => { active = false; };
  }, [company?.id, selectedAsset?.id]);

  async function run(action) {
    setBusy(true); setError("");
    try {
      await action();
      await refresh();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }

  const cell = { padding: "6px 8px", borderBottom: "1px solid rgba(127,127,127,.2)" };
  const now = new Date();

  return (
    <section style={{ display: "grid", gap: 16, padding: 16 }}>
      <header>
        <h2 style={{ margin: 0 }}>{t.title}</h2>
        <p style={{ margin: "4px 0 0" }}>{t.subtitle}</p>
        <p style={{ margin: "4px 0 0", opacity: 0.75 }}>{t.note}</p>
      </header>
      {error && <div role="alert">{error}</div>}
      <div aria-label={t.telemetry} style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 10 }}>
        {[
          [t.totalAssets, assets.length],
          [t.assignedAssets, assets.filter((asset) => Boolean(asset.project_id)).length],
          [t.locatedAssets, assets.filter((asset) => Boolean(asset.location)).length],
        ].map(([label, value]) => (
          <div key={label} style={{ border: "1px solid rgba(127,127,127,.3)", borderRadius: 10, padding: 12 }}>
            <div style={{ fontSize: 12, opacity: .75 }}>{label}</div>
            <strong style={{ display: "block", fontSize: 24, marginTop: 4 }}>{value}</strong>
          </div>
        ))}
      </div>



      {WRITE_ROLES.includes(userRole) && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            run(() => createFixedAsset(company.id, {
              ...form,
              useful_life_months: Number(form.useful_life_months),
            }));
          }}
          style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "end" }}
        >
          {[
            ["asset_code", t.code, "text"], ["name", t.name, "text"],
            ["category", t.category, "text"],
            ["acquisition_date", t.acquisition, "date"],
            ["acquisition_cost", t.cost, "number"],
            ["currency", t.currency, "text"],
            ["useful_life_months", t.life, "number"],
            ["residual_value", t.residual, "number"],
            ["location", t.location, "text"],
          ].map(([key, label, type]) => (
            <label key={key} style={{ display: "grid", gap: 4, fontSize: 13 }}>
              <span>{label}</span>
              <input
                type={type} required={key !== "location"} value={form[key]}
                onChange={(e) => setForm({ ...form, [key]: e.target.value })}
              />
            </label>
          ))}
          <button type="submit" disabled={busy}>{t.create}</button>
          <button
            type="button" disabled={busy}
            onClick={() => run(() => runDepreciation(company.id, {
              period_year: now.getFullYear(), period_month: now.getMonth() + 1,
            }))}
          >
            {t.depreciate}
          </button>
          <button type="button" disabled={busy} onClick={refresh}>{t.refresh}</button>
        </form>
      )}

      <section style={{ display: "grid", gap: 8 }}>
        <h3 style={{ margin: 0 }}>{t.upcomingMaintenance}</h3>
        {upcomingMaintenance.length === 0 ? <p>{t.noMaintenance}</p> : (
          <div style={{ overflowX: "auto" }}><table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead><tr>{[t.code, t.name, t.maintenanceDate, t.description, t.dueState, t.maintenanceStatus].map((heading) => <th key={heading} align="start" style={cell}>{heading}</th>)}</tr></thead>
            <tbody>{upcomingMaintenance.map((row) => <tr key={row.id}>
              <td style={cell}>{row.asset_code}</td><td style={cell}>{row.asset_name}</td>
              <td style={cell}>{row.due_date || row.maintenance_date}</td><td style={cell}>{row.description}</td><td style={cell}>{t[row.due_state] || row.due_state}</td><td style={cell}>{t[row.status] || row.status}</td>
            </tr>)}</tbody>
          </table></div>
        )}
      </section>

      {assets.length === 0 ? <p>{t.empty}</p> : (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr>
                {[t.code, t.name, t.category, t.location, t.project, t.status, t.cost,
                  t.accumulated, t.nbv, t.selectAsset].map((heading) => (
                  <th key={heading} align="start" style={cell}>{heading}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {assets.map((row) => (
                <tr key={row.id}>
                  <td style={cell}>{row.asset_code}</td>
                  <td style={cell}>{row.name}</td>
                  <td style={cell}>{row.category}</td>
                  <td style={cell}>{row.location || "—"}</td>
                  <td style={cell}>{projects.find((project) => project.id === row.project_id)?.name || "—"}</td>
                  <td style={cell}>{row.status}</td>
                  <td style={cell}>{row.acquisition_cost} {row.currency}</td>
                  <td style={cell}>{row.accumulated_depreciation} {row.currency}</td>
                  <td style={cell}>{row.net_book_value} {row.currency}</td>
                  <td style={cell}><button type="button" onClick={() => { setSelectedAsset(row); setAssignmentForm({ to_project_id: row.project_id || "", to_location: row.location || "", to_responsible_membership_id: row.responsible_membership_id || "", transfer_date: new Date().toISOString().slice(0, 10), reason: "" }); }}>{t.selectAsset}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}


      {selectedAsset && (
        <section style={{ border: "1px solid rgba(127,127,127,.3)", borderRadius: 12, padding: 14, display: "grid", gap: 12 }}>
          <header>
            <h3 style={{ margin: 0 }}>{t.maintenance}: {selectedAsset.asset_code} — {selectedAsset.name}</h3>
            <p style={{ margin: "4px 0 0", opacity: .75 }}>{t.telemetry}: {t.telemetryPending}</p>
            <div role="status" aria-live="polite" style={{ display: "grid", gap: 6, marginTop: 10, padding: 12, border: "1px solid rgba(127,127,127,.3)", borderRadius: 8 }}>
              <strong>{t.telemetryStatus}: {t.liveUnavailable}</strong>
              <span>{telematicsStatus?.message || t.adapterStatus}</span>
              {Array.isArray(telematicsStatus?.providers) && telematicsStatus.providers.length > 0 && <small>{telematicsStatus.providers.join(", ")}</small> }
              <small>{t.telemetrySource}</small>
            </div>
          </header>
          <section style={{ display: "grid", gap: 8 }}>
            <h4 style={{ margin: 0 }}>{t.assignment}</h4>
            <p style={{ margin: 0, opacity: .75 }}>{t.project}: {projects.find((project) => project.id === selectedAsset.project_id)?.name || selectedAsset.project_id || "—"}</p>
            {USAGE_WRITE_ROLES.includes(userRole) && (
              <form onSubmit={(event) => {
                event.preventDefault();
                if (!assignmentForm.to_project_id && !assignmentForm.to_location.trim()) return;
                run(async () => {
                  const result = await fixedAssetAction(company.id, selectedAsset.id, "transfer", {
                    ...assignmentForm,
                    to_project_id: assignmentForm.to_project_id || null,
                    to_responsible_membership_id: assignmentForm.to_responsible_membership_id || null,
                    to_location: assignmentForm.to_location.trim() || null,
                  });
                  setSelectedAsset(result.asset);
                  setAssignmentForm({ to_project_id: result.asset.project_id || "", to_location: result.asset.location || "", to_responsible_membership_id: result.asset.responsible_membership_id || "", transfer_date: new Date().toISOString().slice(0, 10), reason: "" });
                });
              }} style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "end" }}>
                <label style={{ display: "grid", gap: 4 }}>{t.project}
                  <select value={assignmentForm.to_project_id} onChange={(e) => setAssignmentForm({ ...assignmentForm, to_project_id: e.target.value })}>
                    <option value="" disabled>{projects.length ? t.selectProject : t.noProjects}</option>
                    {projects.map((project) => <option key={project.id} value={project.id}>{project.project_code} — {project.name}</option>)}
                  </select>
                </label>
                <label style={{ display: "grid", gap: 4 }}>{t.operator}
                  <select value={assignmentForm.to_responsible_membership_id} onChange={(e) => setAssignmentForm({ ...assignmentForm, to_responsible_membership_id: e.target.value })}>
                    <option value="" disabled>{operators.length ? t.selectOperator : t.noOperators}</option>
                    {operators.map((operator) => <option key={operator.membership_id} value={operator.membership_id}>{operator.full_name} — {operator.role}</option>)}
                  </select>
                </label>
                <label style={{ display: "grid", gap: 4 }}>{t.transferLocation}
                  <input maxLength={250} value={assignmentForm.to_location} onChange={(e) => setAssignmentForm({ ...assignmentForm, to_location: e.target.value })} />
                </label>
                <label style={{ display: "grid", gap: 4 }}>{t.transferDate}
                  <input required type="date" value={assignmentForm.transfer_date} onChange={(e) => setAssignmentForm({ ...assignmentForm, transfer_date: e.target.value })} />
                </label>
                <label style={{ display: "grid", gap: 4 }}>{t.transferReason}
                  <input required minLength={3} maxLength={2000} value={assignmentForm.reason} onChange={(e) => setAssignmentForm({ ...assignmentForm, reason: e.target.value })} />
                </label>
                <button type="submit" disabled={busy || (!assignmentForm.to_project_id && !assignmentForm.to_location.trim())}>{t.assignEquipment}</button>
              </form>
            )}
          </section>
          <section style={{ display: "grid", gap: 8 }}>
            <h4 style={{ margin: 0 }}>{t.fuelUsage}</h4>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8 }}>
              <div style={{ border: "1px solid rgba(127,127,127,.3)", borderRadius: 10, padding: 10, display: "grid", gap: 4 }}><small>{t.totalEngineHours}</small><strong>{usageRows.reduce((sum, row) => sum + Number(row.engine_hours_delta || 0), 0).toFixed(2)}</strong></div>
              <div style={{ border: "1px solid rgba(127,127,127,.3)", borderRadius: 10, padding: 10, display: "grid", gap: 4 }}><small>{t.totalFuelQuantity}</small><strong>{usageRows.reduce((sum, row) => sum + Number(row.fuel_quantity || 0), 0).toFixed(2)}</strong></div>
              <div style={{ border: "1px solid rgba(127,127,127,.3)", borderRadius: 10, padding: 10, display: "grid", gap: 4 }}><small>{t.totalFuelCost}</small><strong>{usageRows.reduce((sum, row) => sum + Number(row.fuel_total_cost || 0), 0).toFixed(2)} {selectedAsset.currency}</strong></div>
            </div>
            <small style={{ opacity: 0.75 }}>{t.usageSummaryScope}</small>
            {USAGE_WRITE_ROLES.includes(userRole) && (
              <form onSubmit={(event) => {
                event.preventDefault();
                run(async () => {
                  await createFixedAssetUsage(company.id, selectedAsset.id, {
                    usage_date: usageForm.usage_date,
                    engine_hours_start: usageForm.engine_hours_start || null,
                    engine_hours_end: usageForm.engine_hours_end || null,
                    fuel_quantity: usageForm.fuel_quantity || null,
                    fuel_unit_price: usageForm.fuel_unit_price || null,
                    notes: usageForm.notes || null,
                  });
                  const rows = await getFixedAssetUsage(company.id, selectedAsset.id);
                  setUsageRows(Array.isArray(rows) ? rows : []);
                  setUsageForm({ usage_date: new Date().toISOString().slice(0, 10), engine_hours_start: "", engine_hours_end: "", fuel_quantity: "", fuel_unit_price: "", notes: "" });
                });
              }} style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "end" }}>
                <label style={{ display: "grid", gap: 4 }}>{t.usageDate}
                  <input required type="date" value={usageForm.usage_date} onChange={(e) => setUsageForm({ ...usageForm, usage_date: e.target.value })} />
                </label>
                <label style={{ display: "grid", gap: 4 }}>{t.engineStart}
                  <input type="number" min="0" step="0.0001" value={usageForm.engine_hours_start} onChange={(e) => setUsageForm({ ...usageForm, engine_hours_start: e.target.value })} />
                </label>
                <label style={{ display: "grid", gap: 4 }}>{t.engineEnd}
                  <input type="number" min="0" step="0.0001" value={usageForm.engine_hours_end} onChange={(e) => setUsageForm({ ...usageForm, engine_hours_end: e.target.value })} />
                </label>
                <label style={{ display: "grid", gap: 4 }}>{t.fuelQuantity}
                  <input type="number" min="0.0001" step="0.0001" value={usageForm.fuel_quantity} onChange={(e) => setUsageForm({ ...usageForm, fuel_quantity: e.target.value })} />
                </label>
                <label style={{ display: "grid", gap: 4 }}>{t.fuelUnitPrice}
                  <input type="number" min="0.0001" step="0.0001" value={usageForm.fuel_unit_price} onChange={(e) => setUsageForm({ ...usageForm, fuel_unit_price: e.target.value })} />
                </label>
                <label style={{ display: "grid", gap: 4 }}>{t.description}
                  <input maxLength={2000} value={usageForm.notes} onChange={(e) => setUsageForm({ ...usageForm, notes: e.target.value })} />
                </label>
                <button type="submit" disabled={busy}>{t.saveUsage}</button>
              </form>
            )}
            {usageRows.length === 0 ? <p>{t.noUsage}</p> : (
              <div style={{ overflowX: "auto" }}><table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <thead><tr>{[t.usageDate, t.engineHours, t.fuelQuantity, t.fuelTotal, t.currency, t.projectExpenseStatus, t.source].map((h) => <th key={h} align="start" style={cell}>{h}</th>)}</tr></thead>
                <tbody>{usageRows.map((row) => <tr key={row.id}>
                  <td style={cell}>{row.usage_date}</td>
                  <td style={cell}>{row.engine_hours_delta ?? "—"}</td>
                  <td style={cell}>{row.fuel_quantity ?? "—"}</td>
                  <td style={cell}>{row.fuel_total_cost ?? "—"}</td>
                  <td style={cell}>{row.currency}</td>
                  <td style={cell}>{row.project_expense_status || "—"}</td>
                  <td style={cell}>{row.source === "device" ? (row.provider_code || t.device) : t.manual}</td>
                </tr>)}</tbody>
              </table></div>
            )}
          </section>
          <section style={{ display: "grid", gap: 8 }}>
            <h4 style={{ margin: 0 }}>{t.events}</h4>
            {assetEvents.length === 0 ? <p>{t.noEvents}</p> : (
              <div style={{ overflowX: "auto" }}><table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <thead><tr>{[t.transferDate, t.from, t.to, t.eventReason].map((heading) => <th key={heading} align="start" style={cell}>{heading}</th>)}</tr></thead>
                <tbody>{assetEvents.map((event) => {
                  const fromProject = projects.find((project) => project.id === event.from_project_id)?.name || event.from_project_id || "—";
                  const toProject = projects.find((project) => project.id === event.to_project_id)?.name || event.to_project_id || "—";
                  return <tr key={event.id}><td style={cell}>{event.event_date}</td><td style={cell}>{event.from_location || fromProject}</td><td style={cell}>{event.to_location || toProject}</td><td style={cell}>{event.reason || event.event_type}</td></tr>;
                })}</tbody>
              </table></div>
            )}
          </section>
          <section style={{ display: "grid", gap: 8 }}>
            <h4 style={{ margin: 0 }}>{t.documents}</h4>
            {WRITE_ROLES.includes(userRole) && (
              <form onSubmit={(event) => {
                event.preventDefault();
                run(async () => {
                  await createFixedAssetDocument(company.id, selectedAsset.id, documentForm);
                  const rows = await getFixedAssetDocuments(company.id, selectedAsset.id);
                  setAssetDocuments(Array.isArray(rows) ? rows : []);
                  setDocumentForm({ document_type: "warranty", title: "", reference: "" });
                });
              }} style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "end" }}>
                <label style={{ display: "grid", gap: 4 }}>{t.documentType}
                  <select value={documentForm.document_type} onChange={(e) => setDocumentForm({ ...documentForm, document_type: e.target.value })}>
                    {["invoice", "warranty", "registration", "insurance", "inspection", "other"].map((value) => <option key={value} value={value}>{value}</option>)}
                  </select>
                </label>
                <label style={{ display: "grid", gap: 4 }}>{t.documentTitle}
                  <input required minLength={2} maxLength={250} value={documentForm.title} onChange={(e) => setDocumentForm({ ...documentForm, title: e.target.value })} />
                </label>
                <label style={{ display: "grid", gap: 4 }}>{t.documentReference}
                  <input required maxLength={500} value={documentForm.reference} onChange={(e) => setDocumentForm({ ...documentForm, reference: e.target.value })} />
                </label>
                <button type="submit" disabled={busy}>{t.addDocument}</button>
              </form>
            )}
            {assetDocuments.length === 0 ? <p>{t.noDocuments}</p> : (
              <ul style={{ margin: 0 }}>
                {assetDocuments.map((doc) => <li key={doc.id}>{doc.title} — {doc.document_type} — {doc.reference}</li>)}
              </ul>
            )}
          </section>
          {WRITE_ROLES.includes(userRole) && (
            <form onSubmit={(event) => {
              event.preventDefault();
              run(async () => {
                await createFixedAssetMaintenance(company.id, selectedAsset.id, {
                  ...maintenanceForm,
                  cost: maintenanceForm.cost || "0",
                  next_due_date: maintenanceForm.next_due_date || null,
                  currency: selectedAsset.currency,
                });
                const rows = await getFixedAssetMaintenance(company.id, selectedAsset.id);
                setMaintenanceRows(Array.isArray(rows) ? rows : []);
                setMaintenanceForm({ maintenance_date: new Date().toISOString().slice(0, 10), description: "", cost: "0", status: "completed", next_due_date: "" });
              });
            }} style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "end" }}>
              <label style={{ display: "grid", gap: 4 }}>{t.maintenanceDate}<input required type="date" value={maintenanceForm.maintenance_date} onChange={(e) => setMaintenanceForm({ ...maintenanceForm, maintenance_date: e.target.value })} /></label>
              <label style={{ display: "grid", gap: 4 }}>{t.description}<input required minLength={3} value={maintenanceForm.description} onChange={(e) => setMaintenanceForm({ ...maintenanceForm, description: e.target.value })} /></label>
              <label style={{ display: "grid", gap: 4 }}>{t.maintenanceCost}<input type="number" min="0" step="0.0001" value={maintenanceForm.cost} onChange={(e) => setMaintenanceForm({ ...maintenanceForm, cost: e.target.value })} /></label>
              <label style={{ display: "grid", gap: 4 }}>{t.nextDue}<input type="date" value={maintenanceForm.next_due_date} onChange={(e) => setMaintenanceForm({ ...maintenanceForm, next_due_date: e.target.value })} /></label>
              <label style={{ display: "grid", gap: 4 }}>{t.maintenanceStatus}
                <select value={maintenanceForm.status} onChange={(e) => setMaintenanceForm({ ...maintenanceForm, status: e.target.value })}>
                  {["scheduled", "completed", "cancelled"].map((value) => <option key={value} value={value}>{t[value]}</option>)}
                </select>
              </label>

              <button type="submit" disabled={busy}>{t.saveMaintenance}</button>
              <button type="button" onClick={() => setSelectedAsset(null)}>{t.close}</button>
            </form>
          )}
          {maintenanceRows.length === 0 ? <p>{t.noMaintenance}</p> : (
            <div style={{ overflowX: "auto" }}><table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <thead><tr>{[t.maintenanceDate, t.description, t.maintenanceCost, t.status, t.projectExpenseStatus, t.nextDue].map((h) => <th key={h} align="start" style={cell}>{h}</th>)}</tr></thead>
              <tbody>{maintenanceRows.map((row) => <tr key={row.id}><td style={cell}>{row.maintenance_date}</td><td style={cell}>{row.description}</td><td style={cell}>{row.cost} {row.currency}</td><td style={cell}>{row.status}</td><td style={cell}>{row.project_expense_status ? (t[row.project_expense_status] || row.project_expense_status) : "—"}</td><td style={cell}>{row.next_due_date || "—"}</td></tr>)}</tbody>
            </table></div>
          )}
        </section>
      )}

      <div>
        <h3>{t.payables}</h3>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr>
                {[t.direction, t.party, t.invoice, t.due, t.bucket, t.outstanding]
                  .map((heading) => (
                    <th key={heading} align="start" style={cell}>{heading}</th>
                  ))}
              </tr>
            </thead>
            <tbody>
              {payables.map((row, index) => (
                <tr key={`${row.invoice_id}-${row.installment_id || index}`}>
                  <td style={cell}>{row.direction}</td>
                  <td style={cell}>{row.party_name || "—"}</td>
                  <td style={cell}>{row.invoice_number}</td>
                  <td style={cell}>{row.due_date || "—"}</td>
                  <td style={cell}>{row.bucket} ({row.due_state})</td>
                  <td style={cell}>{row.outstanding} {row.currency}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div>
        <h3>{t.advances}</h3>
        <ul style={{ margin: "4px 0" }}>
          {advances.map((row) => (
            <li key={row.id}>
              {row.reference} — {row.supplier_name || row.supplier_id} —{" "}
              {row.remaining_amount} {row.currency} ({row.bucket})
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
