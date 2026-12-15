import React, { useCallback, useEffect, useState } from "react";
import {
  getCustomerServiceDashboard, listCustomerServiceTeams,
  createCustomerServiceTeam, listSlaPolicies, createSlaPolicy,
  listSlaHolidays, createSlaHoliday, evaluateSla, listServiceTickets,
  createServiceTicket, updateServiceTicket, serviceTicketAction,
  listTicketCommunications, createTicketCommunication,
  getTicketTimeline, listTicketTasks, createTicketTask,
  completeTicketTask, listComplaints, createComplaint,
  updateComplaint, complaintAction, setComplaintCompensation,
  listWarranties, createWarranty, voidWarranty, listReturnRequests,
  createReturnRequest, returnRequestAction, listCustomerFeedback,
  createCustomerFeedback, getFeedbackTrends, getCustomerProfile,
  getSalesCustomers, getSalesItems, getSalesWarehouses,
} from "./services/api";
import {
  CS_CREATE_ROLES, CS_UPDATE_ROLES, CS_MANAGER_ROLES,
  CS_STRICT_MANAGER_ROLES, CS_FINANCE_VIEW_ROLES,
  CS_INTERNAL_NOTE_ROLES, TICKET_TRANSITIONS, TICKET_STATUSES,
  TICKET_CATEGORIES, TICKET_PRIORITIES, TICKET_CHANNELS,
  CUSTOMER_TYPES, COMMUNICATION_KINDS, COMPLAINT_SEVERITIES,
  COMPLAINT_STATUSES, RETURN_TYPES, RETURN_STATUSES,
  WARRANTY_COVERAGES, returnRequestActions, complaintActions,
  hasRole, humanize,
} from "./services/operationsPaths";
import {
  commonLabels, Field, Badge, statusTone, Metric, Tabs, DataTable,
  KeyValues, cardStyle, formStyle, fmtDate, fmtDateTime, nameOf,
} from "./OperationsShared";

// Batch M5: customer-service workspace over the M4 APIs. Internal
// notes are visibly marked and only requested for roles the API
// allows to see them; compensation/financial amounts render only
// when the API returns them (finance roles).
const labels = {
  ar: {
    title: "خدمة العملاء", subtitle: "التذاكر والشكاوى واتفاقيات الخدمة والمرتجعات والضمان",
    dashboard: "لوحة المؤشرات", tickets: "التذاكر", complaints: "الشكاوى",
    sla: "اتفاقيات الخدمة والفرق", returns: "المرتجعات والضمان",
    feedback: "آراء العملاء", profile: "ملف العميل",
    openTickets: "تذاكر مفتوحة", breached: "تجاوزت اتفاقية الخدمة",
    atRisk: "معرضة للخطر/متجاوزة", avgFirst: "متوسط أول رد (دقيقة)",
    avgResolution: "متوسط الحل (دقيقة)", slaCompliance: "الالتزام %",
    feedbackAvg: "متوسط التقييم", subject: "الموضوع", description: "الوصف",
    channel: "القناة", customerType: "نوع العميل", team: "الفريق",
    agent: "الوكيل", agentUserId: "رقم مستخدم الوكيل",
    slaStatus: "حالة الاتفاقية", firstDue: "استحقاق أول رد",
    resolutionDue: "استحقاق الحل", assign: "إسناد", reopen: "إعادة فتح",
    resetSla: "إعادة ضبط الاتفاقية", resolutionSummary: "ملخص الحل",
    communications: "التواصل", internalNote: "ملاحظة داخلية",
    customerVisible: "مرئي للعميل", addCommunication: "إضافة تواصل",
    kind: "النوع", body: "النص", delivery: "حالة التسليم",
    notSent: "لم يُرسل من النظام (سجل فقط)", customerView: "معاينة عرض العميل",
    timeline: "الخط الزمني", tasks: "مهام المتابعة", addTask: "إضافة مهمة",
    complete: "إكمال", dueAt: "الاستحقاق", severity: "الخطورة",
    department: "القسم", rootCause: "السبب الجذري",
    corrective: "الإجراء التصحيحي", preventive: "الإجراء الوقائي",
    resolution: "الحل", escalate: "تصعيد", investigate: "بدء التحقيق",
    submitResolution: "تقديم الحل للاعتماد", approveResolution: "اعتماد الحل",
    rejectResolution: "رفض الحل", verifyClosure: "التحقق والإغلاق",
    compensation: "التعويض", setCompensation: "تعيين التعويض",
    approveCompensation: "اعتماد التعويض", currency: "العملة",
    financeRestricted: "المبالغ المالية مقيدة لأدوار المالية",
    policies: "سياسات الاتفاقية", firstResponse: "أول رد (دقيقة عمل)",
    resolutionMinutes: "الحل (دقيقة عمل)", workingDays: "أيام العمل (1-7)",
    workStart: "بدء العمل", workEnd: "نهاية العمل", timezone: "المنطقة الزمنية",
    holidays: "العطلات", addHoliday: "إضافة عطلة", holidayName: "اسم العطلة",
    teams: "الفرق", evaluateSla: "تقييم اتفاقيات الخدمة",
    returnRequests: "طلبات المرتجعات", warranties: "الضمانات",
    requestType: "نوع الطلب", warranty: "الضمان", coverage: "التغطية",
    startDate: "تاريخ البدء", expiryDate: "تاريخ الانتهاء",
    coveredToday: "مشمول اليوم", void: "إبطال", authorize: "اعتماد الطلب",
    reject: "رفض", receive: "استلام", inspect: "فحص", verify: "تحقق",
    startRepair: "بدء الإصلاح", approveReplacement: "اعتماد الاستبدال",
    executeReturn: "تنفيذ المرتجع", financeApproveRefund: "اعتماد المالية للاسترداد",
    close: "إغلاق", cancel: "إلغاء", inspectionResult: "نتيجة الفحص",
    refundAmount: "مبلغ الاسترداد", invoiceId: "رقم الفاتورة",
    creditNoteNumber: "رقم إشعار الدائن", returnNumber: "رقم المرتجع",
    rating: "التقييم", comment: "التعليق", trends: "الاتجاهات",
    groupBy: "تجميع حسب", average: "المتوسط", count: "العدد",
    selectCustomer: "اختر عميلًا", outstanding: "الرصيد المستحق",
    creditLimit: "حد الائتمان", invoiced: "إجمالي الفواتير المرحلة",
    orders: "أوامر البيع", invoices: "الفواتير", deliveries: "التسليمات",
    escalation: "مستوى التصعيد", reopenCount: "مرات إعادة الفتح",
  },
  en: {
    title: "Customer Service",
    subtitle: "Tickets, complaints, SLA, returns and warranty",
    dashboard: "Dashboard", tickets: "Tickets", complaints: "Complaints",
    sla: "SLA & teams", returns: "Returns & warranty",
    feedback: "Feedback", profile: "Customer profile",
    openTickets: "Open tickets", breached: "SLA breached",
    atRisk: "At risk / breached now",
    avgFirst: "Avg first response (min)",
    avgResolution: "Avg resolution (min)", slaCompliance: "SLA compliance %",
    feedbackAvg: "Feedback average", subject: "Subject",
    description: "Description", channel: "Channel",
    customerType: "Customer type", team: "Team", agent: "Agent",
    agentUserId: "Agent user ID", slaStatus: "SLA status",
    firstDue: "First response due", resolutionDue: "Resolution due",
    assign: "Assign", reopen: "Reopen", resetSla: "Reset SLA",
    resolutionSummary: "Resolution summary",
    communications: "Communications", internalNote: "Internal note",
    customerVisible: "Customer-visible",
    addCommunication: "Add communication", kind: "Kind", body: "Body",
    delivery: "Delivery status",
    notSent: "Not sent by system (record only)",
    customerView: "Preview customer view", timeline: "Timeline",
    tasks: "Follow-up tasks", addTask: "Add task", complete: "Complete",
    dueAt: "Due at", severity: "Severity", department: "Department",
    rootCause: "Root cause", corrective: "Corrective action",
    preventive: "Preventive action", resolution: "Resolution",
    escalate: "Escalate", investigate: "Start investigation",
    submitResolution: "Submit resolution",
    approveResolution: "Approve resolution",
    rejectResolution: "Reject resolution",
    verifyClosure: "Verify & close", compensation: "Compensation",
    setCompensation: "Set compensation",
    approveCompensation: "Approve compensation", currency: "Currency",
    financeRestricted: "Financial amounts are restricted to finance roles",
    policies: "SLA policies", firstResponse: "First response (business min)",
    resolutionMinutes: "Resolution (business min)",
    workingDays: "Working days (1-7)", workStart: "Work start",
    workEnd: "Work end", timezone: "Timezone", holidays: "Holidays",
    addHoliday: "Add holiday", holidayName: "Holiday name",
    teams: "Teams", evaluateSla: "Evaluate SLA",
    returnRequests: "Return requests", warranties: "Warranties",
    requestType: "Request type", warranty: "Warranty",
    coverage: "Coverage", startDate: "Start date", expiryDate: "Expiry date",
    coveredToday: "Covered today", void: "Void", authorize: "Authorize",
    reject: "Reject", receive: "Receive", inspect: "Inspect",
    verify: "Verify", startRepair: "Start repair",
    approveReplacement: "Approve replacement",
    executeReturn: "Execute return",
    financeApproveRefund: "Finance-approve refund", close: "Close",
    cancel: "Cancel", inspectionResult: "Inspection result",
    refundAmount: "Refund amount", invoiceId: "Invoice ID",
    creditNoteNumber: "Credit note number", returnNumber: "Return number",
    rating: "Rating", comment: "Comment", trends: "Trends",
    groupBy: "Group by", average: "Average", count: "Count",
    selectCustomer: "Select a customer", outstanding: "Outstanding balance",
    creditLimit: "Credit limit", invoiced: "Posted invoice total",
    orders: "Sales orders", invoices: "Invoices", deliveries: "Deliveries",
    escalation: "Escalation level", reopenCount: "Reopen count",
  },
  fr: {
    title: "Service client",
    subtitle: "Tickets, réclamations, SLA, retours et garantie",
    dashboard: "Tableau de bord", tickets: "Tickets",
    complaints: "Réclamations", sla: "SLA et équipes",
    returns: "Retours et garantie", feedback: "Avis clients",
    profile: "Profil client", openTickets: "Tickets ouverts",
    breached: "SLA dépassé", atRisk: "À risque / dépassé",
    avgFirst: "Première réponse moy. (min)",
    avgResolution: "Résolution moy. (min)",
    slaCompliance: "Conformité SLA %", feedbackAvg: "Note moyenne",
    subject: "Sujet", description: "Description", channel: "Canal",
    customerType: "Type de client", team: "Équipe", agent: "Agent",
    agentUserId: "ID utilisateur de l'agent", slaStatus: "Statut SLA",
    firstDue: "Première réponse due", resolutionDue: "Résolution due",
    assign: "Assigner", reopen: "Rouvrir", resetSla: "Réinitialiser le SLA",
    resolutionSummary: "Résumé de résolution",
    communications: "Communications", internalNote: "Note interne",
    customerVisible: "Visible par le client",
    addCommunication: "Ajouter", kind: "Type", body: "Texte",
    delivery: "Statut d'envoi",
    notSent: "Non envoyé par le système (enregistrement)",
    customerView: "Aperçu vue client", timeline: "Chronologie",
    tasks: "Tâches de suivi", addTask: "Ajouter une tâche",
    complete: "Terminer", dueAt: "Échéance", severity: "Gravité",
    department: "Département", rootCause: "Cause racine",
    corrective: "Action corrective", preventive: "Action préventive",
    resolution: "Résolution", escalate: "Escalader",
    investigate: "Commencer l'enquête",
    submitResolution: "Soumettre la résolution",
    approveResolution: "Approuver la résolution",
    rejectResolution: "Rejeter la résolution",
    verifyClosure: "Vérifier et clôturer", compensation: "Compensation",
    setCompensation: "Définir la compensation",
    approveCompensation: "Approuver la compensation", currency: "Devise",
    financeRestricted: "Montants réservés aux rôles finance",
    policies: "Politiques SLA",
    firstResponse: "Première réponse (min ouvrées)",
    resolutionMinutes: "Résolution (min ouvrées)",
    workingDays: "Jours ouvrés (1-7)", workStart: "Début",
    workEnd: "Fin", timezone: "Fuseau horaire", holidays: "Jours fériés",
    addHoliday: "Ajouter un jour férié", holidayName: "Nom du jour férié",
    teams: "Équipes", evaluateSla: "Évaluer le SLA",
    returnRequests: "Demandes de retour", warranties: "Garanties",
    requestType: "Type de demande", warranty: "Garantie",
    coverage: "Couverture", startDate: "Date de début",
    expiryDate: "Date d'expiration", coveredToday: "Couvert aujourd'hui",
    void: "Annuler", authorize: "Autoriser", reject: "Rejeter",
    receive: "Réceptionner", inspect: "Inspecter", verify: "Vérifier",
    startRepair: "Commencer la réparation",
    approveReplacement: "Approuver le remplacement",
    executeReturn: "Exécuter le retour",
    financeApproveRefund: "Approuver le remboursement (finance)",
    close: "Clôturer", cancel: "Annuler",
    inspectionResult: "Résultat d'inspection",
    refundAmount: "Montant du remboursement", invoiceId: "ID de facture",
    creditNoteNumber: "N° d'avoir", returnNumber: "N° de retour",
    rating: "Note", comment: "Commentaire", trends: "Tendances",
    groupBy: "Grouper par", average: "Moyenne", count: "Nombre",
    selectCustomer: "Choisir un client", outstanding: "Solde dû",
    creditLimit: "Limite de crédit", invoiced: "Total factures comptabilisées",
    orders: "Commandes de vente", invoices: "Factures",
    deliveries: "Livraisons", escalation: "Niveau d'escalade",
    reopenCount: "Réouvertures",
  },
};

const clean = (payload) => Object.fromEntries(
  Object.entries(payload).map(([key, value]) => [
    key, value === "" ? null : value]));
const stamp = () => Date.now().toString().slice(-8);

export default function CustomerServiceWorkspace({ company, language = "en", userRole }) {
  const t = { ...commonLabels.en, ...(commonLabels[language] || {}),
    ...labels.en, ...(labels[language] || {}) };
  const [tab, setTab] = useState("dashboard");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [data, setData] = useState({
    dashboard: null, tickets: [], complaints: [], returns: [],
    warranties: [], feedback: [], trends: null, policies: [],
    teams: [], customers: [], items: [], warehouses: [],
  });
  const canCreate = hasRole(CS_CREATE_ROLES, userRole);
  const canUpdate = hasRole(CS_UPDATE_ROLES, userRole);
  const isManager = hasRole(CS_MANAGER_ROLES, userRole);
  const isStrictManager = hasRole(CS_STRICT_MANAGER_ROLES, userRole);
  const canViewFinance = hasRole(CS_FINANCE_VIEW_ROLES, userRole);
  const canSeeInternal = hasRole(CS_INTERNAL_NOTE_ROLES, userRole);

  const load = useCallback(async () => {
    if (!company?.id) return;
    setLoading(true); setError("");
    const safe = (promise, fallback = []) => promise.catch(() => fallback);
    try {
      const [dashboard, tickets, complaints, returns, warranties,
        feedback, trends, policies, teams, customers, items,
        warehouses] = await Promise.all([
        getCustomerServiceDashboard(company.id),
        safe(listServiceTickets(company.id)),
        safe(listComplaints(company.id)),
        safe(listReturnRequests(company.id)),
        safe(listWarranties(company.id)),
        safe(listCustomerFeedback(company.id)),
        safe(getFeedbackTrends(company.id), null),
        safe(listSlaPolicies(company.id)),
        safe(listCustomerServiceTeams(company.id)),
        safe(getSalesCustomers(company.id)),
        safe(getSalesItems(company.id)),
        safe(getSalesWarehouses(company.id)),
      ]);
      setData({ dashboard, tickets, complaints, returns, warranties,
        feedback, trends, policies, teams, customers, items, warehouses });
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

  const customerName = (id) => nameOf(data.customers, id,
    (c) => `${c.customer_code} — ${c.name}`);
  const itemName = (id) => nameOf(data.items, id,
    (i) => `${i.sku} — ${i.name}`);
  const teamName = (id) => nameOf(data.teams, id,
    (x) => `${x.code} — ${x.name}`);
  const options = (rows, render) => rows.map((row) => (
    <option key={row.id} value={row.id}>{render(row)}</option>));
  const enumOptions = (values) => values.map((value) => (
    <option key={value} value={value}>{humanize(value)}</option>));

  function grouped(label, values) {
    return (
      <div style={cardStyle}>
        <h3 style={{ margin: 0 }}>{label}</h3>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
          {Object.entries(values || {}).map(([key, count]) => (
            <span key={key}><Badge value={key}
              tone={statusTone(key)} /> {count}</span>))}
          {!Object.keys(values || {}).length && <span>{t.empty}</span>}
        </div>
      </div>
    );
  }

  function dashboardTab() {
    const d = data.dashboard || {};
    return (
      <div style={{ display: "grid", gap: 16 }}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
          <Metric label={t.openTickets} value={d.tickets_open}
            hint={`${t.tickets}: ${d.tickets_total ?? "—"}`} />
          <Metric label={t.breached} value={d.tickets_breached} />
          <Metric label={t.atRisk}
            value={d.tickets_at_risk_or_breached_now} />
          <Metric label={t.avgFirst}
            value={d.average_first_response_minutes} />
          <Metric label={t.avgResolution}
            value={d.average_resolution_minutes} />
          <Metric label={t.slaCompliance}
            value={d.sla_compliance_percent} />
          <Metric label={t.feedbackAvg} value={d.feedback_average}
            hint={`${t.count}: ${d.feedback_count ?? "—"}`} />
        </div>
        {grouped(`${t.tickets} · ${t.status}`, d.tickets_by_status)}
        {grouped(`${t.tickets} · ${t.priority}`, d.tickets_by_priority)}
        {grouped(`${t.tickets} · ${t.category}`, d.tickets_by_category)}
        {grouped(`${t.complaints} · ${t.status}`, d.complaints_by_status)}
        {grouped(`${t.returns} · ${t.status}`, d.return_requests_by_status)}
        {grouped(`${t.agent} · ${t.openTickets}`, d.agent_workload_open)}
      </div>
    );
  }

  // ---------------------------------------------------------- tickets
  const [ticketFilters, setTicketFilters] = useState({
    status: "", priority: "", category: "",
  });
  const [ticketForm, setTicketForm] = useState(null);
  const [selectedTicketId, setSelectedTicketId] = useState("");

  function ticketsTab() {
    let rows = data.tickets;
    if (ticketFilters.status) {
      rows = rows.filter((x) => x.status === ticketFilters.status);
    }
    if (ticketFilters.priority) {
      rows = rows.filter((x) => x.priority === ticketFilters.priority);
    }
    if (ticketFilters.category) {
      rows = rows.filter((x) => x.category === ticketFilters.category);
    }
    return (
      <div style={{ display: "grid", gap: 16 }}>
        <div style={formStyle}>
          {[["status", t.status, TICKET_STATUSES],
            ["priority", t.priority, TICKET_PRIORITIES],
            ["category", t.category, TICKET_CATEGORIES]].map(
            ([key, label, values]) => (
              <Field key={key} label={label}>
                <select value={ticketFilters[key]}
                  onChange={(e) => setTicketFilters({
                    ...ticketFilters, [key]: e.target.value })}>
                  <option value="">{t.all}</option>
                  {enumOptions(values)}
                </select>
              </Field>))}
          {canCreate && !ticketForm && (
            <button type="button" onClick={() => setTicketForm({
              ticket_number: `CS-${stamp()}`, customer_id: "",
              customer_type: "standard", category: "general",
              priority: "normal", channel: "phone", subject: "",
              description: "", team_id: "",
            })}>{t.create}</button>)}
        </div>
        {ticketForm && canCreate && (
          <form style={formStyle} onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              const created = await createServiceTicket(
                company.id, clean(ticketForm));
              setTicketForm(null);
              if (created?.id) setSelectedTicketId(created.id);
            });
          }}>
            <Field label={t.number}>
              <input required value={ticketForm.ticket_number}
                onChange={(e) => setTicketForm({
                  ...ticketForm, ticket_number: e.target.value })} />
            </Field>
            <Field label={t.customer}>
              <select required value={ticketForm.customer_id}
                onChange={(e) => setTicketForm({
                  ...ticketForm, customer_id: e.target.value })}>
                <option value="">{t.choose}</option>
                {options(data.customers, (c) => `${c.customer_code} — ${c.name}`)}
              </select>
            </Field>
            {[["category", t.category, TICKET_CATEGORIES],
              ["priority", t.priority, TICKET_PRIORITIES],
              ["channel", t.channel, TICKET_CHANNELS],
              ["customer_type", t.customerType, CUSTOMER_TYPES]].map(
              ([key, label, values]) => (
                <Field key={key} label={label}>
                  <select value={ticketForm[key]}
                    onChange={(e) => setTicketForm({
                      ...ticketForm, [key]: e.target.value })}>
                    {enumOptions(values)}
                  </select>
                </Field>))}
            <Field label={t.team}>
              <select value={ticketForm.team_id}
                onChange={(e) => setTicketForm({
                  ...ticketForm, team_id: e.target.value })}>
                <option value="">{t.choose}</option>
                {options(data.teams, (x) => `${x.code} — ${x.name}`)}
              </select>
            </Field>
            <Field label={t.subject}>
              <input required value={ticketForm.subject}
                onChange={(e) => setTicketForm({
                  ...ticketForm, subject: e.target.value })} />
            </Field>
            <Field label={t.description}>
              <input value={ticketForm.description}
                onChange={(e) => setTicketForm({
                  ...ticketForm, description: e.target.value })} />
            </Field>
            <button type="submit" disabled={busy}>{t.create}</button>
            <button type="button" onClick={() => setTicketForm(null)}>
              {t.close}</button>
          </form>
        )}
        <DataTable t={t} rows={rows}
          searchKeys={["ticket_number", "subject", "status",
            (x) => customerName(x.customer_id)]}
          columns={[
            { key: "number", label: t.number,
              render: (x) => x.ticket_number },
            { key: "subject", label: t.subject },
            { key: "customer", label: t.customer,
              render: (x) => customerName(x.customer_id) },
            { key: "priority", label: t.priority,
              render: (x) => <Badge value={x.priority}
                tone={x.priority === "urgent" ? "danger"
                  : x.priority === "high" ? "warn" : "info"} /> },
            { key: "status", label: t.status, render: (x) => (
              <Badge value={x.status} tone={statusTone(x.status)} />) },
            { key: "sla", label: t.slaStatus, render: (x) => (
              <Badge value={x.sla_status} tone={statusTone(x.sla_status)} />) },
            { key: "agent", label: t.agent,
              render: (x) => x.assigned_agent_user_id ?? "—" },
            { key: "due", label: t.resolutionDue,
              render: (x) => fmtDateTime(x.resolution_due_at) },
            { key: "actions", label: t.actions, render: (x) => (
              <button type="button"
                onClick={() => setSelectedTicketId(
                  selectedTicketId === x.id ? "" : x.id)}>
                {t.details}</button>) },
          ]} />
        {selectedTicketId && (
          <TicketDetail key={selectedTicketId} company={company} t={t}
            ticketId={selectedTicketId} teams={data.teams}
            customerName={customerName} canUpdate={canUpdate}
            isStrictManager={isStrictManager}
            canSeeInternal={canSeeInternal}
            onChanged={load} onClose={() => setSelectedTicketId("")} />
        )}
      </div>
    );
  }

  // ---------------------------------------------------------- complaints
  const [complaintStatus, setComplaintStatus] = useState("");
  const [complaintForm, setComplaintForm] = useState(null);
  const [selectedComplaintId, setSelectedComplaintId] = useState("");
  const [complaintInputs, setComplaintInputs] = useState({
    reason: "", resolution: "", root_cause: "", corrective_action: "",
    compensation_amount: "", compensation_currency: "AED",
  });

  function complaintsTab() {
    const rows = complaintStatus
      ? data.complaints.filter((c) => c.status === complaintStatus)
      : data.complaints;
    const selected = data.complaints.find(
      (c) => c.id === selectedComplaintId);
    const actionButton = (complaint, spec) => {
      const { action } = spec;
      const label = {
        investigate: t.investigate, escalate: t.escalate,
        "submit-resolution": t.submitResolution,
        "approve-resolution": t.approveResolution,
        "reject-resolution": t.rejectResolution,
        "verify-closure": t.verifyClosure,
        compensation: t.setCompensation,
        "approve-compensation": t.approveCompensation,
      }[action] || humanize(action);
      const disabled = busy
        || (spec.reason === "required" && !complaintInputs.reason.trim())
        || (spec.resolution && !complaintInputs.resolution.trim())
        || (spec.compensation && !complaintInputs.compensation_amount);
      return (
        <button key={action} type="button" disabled={disabled}
          onClick={() => run(async () => {
            if (action === "investigate") {
              return updateComplaint(company.id, complaint.id, clean({
                status: "investigating",
                root_cause: complaintInputs.root_cause,
                corrective_action: complaintInputs.corrective_action,
              }));
            }
            if (action === "compensation") {
              return setComplaintCompensation(company.id, complaint.id, {
                compensation_amount: complaintInputs.compensation_amount,
                compensation_currency:
                  complaintInputs.compensation_currency || "AED",
              });
            }
            const payload = spec.resolution ? clean({
              resolution: complaintInputs.resolution,
              root_cause: complaintInputs.root_cause,
              corrective_action: complaintInputs.corrective_action,
            }) : spec.reason ? { reason: complaintInputs.reason } : {};
            return complaintAction(company.id, complaint.id, action, payload);
          })}>{label}</button>
      );
    };
    return (
      <div style={{ display: "grid", gap: 16 }}>
        <div style={formStyle}>
          <Field label={t.status}>
            <select value={complaintStatus}
              onChange={(e) => setComplaintStatus(e.target.value)}>
              <option value="">{t.all}</option>
              {enumOptions(COMPLAINT_STATUSES)}
            </select>
          </Field>
          {canCreate && !complaintForm && (
            <button type="button" onClick={() => setComplaintForm({
              complaint_number: `CMP-${stamp()}`, customer_id: "",
              severity: "major", department: "", description: "",
            })}>{t.create}</button>)}
        </div>
        {complaintForm && canCreate && (
          <form style={formStyle} onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await createComplaint(company.id, clean(complaintForm));
              setComplaintForm(null);
            });
          }}>
            <Field label={t.number}>
              <input required value={complaintForm.complaint_number}
                onChange={(e) => setComplaintForm({
                  ...complaintForm, complaint_number: e.target.value })} />
            </Field>
            <Field label={t.customer}>
              <select required value={complaintForm.customer_id}
                onChange={(e) => setComplaintForm({
                  ...complaintForm, customer_id: e.target.value })}>
                <option value="">{t.choose}</option>
                {options(data.customers, (c) => `${c.customer_code} — ${c.name}`)}
              </select>
            </Field>
            <Field label={t.severity}>
              <select value={complaintForm.severity}
                onChange={(e) => setComplaintForm({
                  ...complaintForm, severity: e.target.value })}>
                {enumOptions(COMPLAINT_SEVERITIES)}
              </select>
            </Field>
            <Field label={t.department}>
              <input value={complaintForm.department}
                onChange={(e) => setComplaintForm({
                  ...complaintForm, department: e.target.value })} />
            </Field>
            <Field label={t.description}>
              <input required value={complaintForm.description}
                onChange={(e) => setComplaintForm({
                  ...complaintForm, description: e.target.value })} />
            </Field>
            <button type="submit" disabled={busy}>{t.create}</button>
            <button type="button" onClick={() => setComplaintForm(null)}>
              {t.close}</button>
          </form>
        )}
        <DataTable t={t} rows={rows}
          searchKeys={["complaint_number", "description", "status",
            (c) => customerName(c.customer_id)]}
          columns={[
            { key: "number", label: t.number,
              render: (c) => c.complaint_number },
            { key: "customer", label: t.customer,
              render: (c) => customerName(c.customer_id) },
            { key: "severity", label: t.severity, render: (c) => (
              <Badge value={c.severity}
                tone={c.severity === "critical" ? "danger"
                  : c.severity === "major" ? "warn" : "info"} />) },
            { key: "status", label: t.status, render: (c) => (
              <Badge value={c.status} tone={statusTone(c.status)} />) },
            { key: "department", label: t.department },
            { key: "escalation", label: t.escalation,
              render: (c) => c.escalation_level },
            ...(canViewFinance ? [{
              key: "compensation", label: t.compensation,
              render: (c) => (c.compensation_amount
                ? `${c.compensation_amount} ${c.compensation_currency || ""}`
                : "—"),
            }] : []),
            { key: "actions", label: t.actions, render: (c) => (
              <button type="button"
                onClick={() => setSelectedComplaintId(
                  selectedComplaintId === c.id ? "" : c.id)}>
                {t.details}</button>) },
          ]} />
        {selected && (
          <div style={cardStyle}>
            <h3 style={{ margin: 0 }}>
              {selected.complaint_number}{" "}
              <Badge value={selected.status}
                tone={statusTone(selected.status)} />
            </h3>
            <KeyValues entries={[
              [t.customer, customerName(selected.customer_id)],
              [t.description, selected.description],
              [t.rootCause, selected.root_cause],
              [t.corrective, selected.corrective_action],
              [t.preventive, selected.preventive_action],
              [t.resolution, selected.resolution],
              ...(canViewFinance ? [[t.compensation,
                selected.compensation_amount
                  ? `${selected.compensation_amount} ${selected.compensation_currency || ""}`
                  : null]] : []),
            ]} />
            {!canViewFinance && (
              <p style={{ margin: 0, opacity: 0.75 }}>{t.financeRestricted}</p>)}
            <div style={formStyle}>
              {[["reason", t.reason], ["resolution", t.resolution],
                ["root_cause", t.rootCause],
                ["corrective_action", t.corrective]].map(([key, label]) => (
                <Field key={key} label={label}>
                  <input value={complaintInputs[key]}
                    onChange={(e) => setComplaintInputs({
                      ...complaintInputs, [key]: e.target.value })} />
                </Field>))}
              {canViewFinance && (
                <>
                  <Field label={t.compensation}>
                    <input type="number" step="any" min="0"
                      value={complaintInputs.compensation_amount}
                      onChange={(e) => setComplaintInputs({
                        ...complaintInputs,
                        compensation_amount: e.target.value })} />
                  </Field>
                  <Field label={t.currency}>
                    <input maxLength={3}
                      value={complaintInputs.compensation_currency}
                      onChange={(e) => setComplaintInputs({
                        ...complaintInputs,
                        compensation_currency: e.target.value.toUpperCase() })} />
                  </Field>
                </>)}
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              {complaintActions(selected.status, userRole)
                .map((spec) => actionButton(selected, spec))}
              {canUpdate && !["closed", "rejected", "resolved",
                "pending_resolution_approval"].includes(selected.status) && (
                <button type="button" disabled={busy} onClick={() => run(() =>
                  updateComplaint(company.id, selected.id, clean({
                    root_cause: complaintInputs.root_cause,
                    corrective_action: complaintInputs.corrective_action,
                  })))}>{t.submit}</button>)}
            </div>
          </div>
        )}
      </div>
    );
  }

  // ---------------------------------------------------------- SLA & teams
  const [policyForm, setPolicyForm] = useState(null);
  const [teamForm, setTeamForm] = useState(null);
  const [holidays, setHolidays] = useState({});
  const [holidayForm, setHolidayForm] = useState({
    policy_id: "", holiday_date: "", name: "",
  });

  function slaTab() {
    return (
      <div style={{ display: "grid", gap: 16 }}>
        <div style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.policies}</h3>
          {isManager && (
            <div>
              <button type="button" disabled={busy}
                onClick={() => run(() => evaluateSla(company.id, {}))}>
                {t.evaluateSla}</button>
            </div>)}
          <DataTable t={t} rows={data.policies}
            searchKeys={["name", "priority", "category"]}
            columns={[
              { key: "name", label: t.name },
              { key: "priority", label: t.priority },
              { key: "category", label: t.category },
              { key: "customer_type", label: t.customerType },
              { key: "first", label: t.firstResponse,
                render: (p) => p.first_response_minutes },
              { key: "resolution", label: t.resolutionMinutes,
                render: (p) => p.resolution_minutes },
              { key: "hours", label: t.workStart,
                render: (p) => `${p.work_start}–${p.work_end} ${p.timezone}` },
              { key: "days", label: t.workingDays,
                render: (p) => (p.working_days || []).join(",") },
              { key: "actions", label: t.holidays, render: (p) => (
                <button type="button" disabled={busy} onClick={async () => {
                  setBusy(true); setError("");
                  try {
                    const rows = await listSlaHolidays(company.id, p.id);
                    setHolidays({ ...holidays, [p.id]: rows || [] });
                    setHolidayForm({ ...holidayForm, policy_id: p.id });
                  } catch (err) { setError(err.message || t.error); }
                  finally { setBusy(false); }
                }}>{t.details}</button>) },
            ]} />
          {Object.entries(holidays).map(([policyId, rows]) => (
            <div key={policyId}>
              <strong>{t.holidays}: </strong>
              {rows.length ? rows.map((h) => (
                <span key={h.id}>{fmtDate(h.holiday_date)} {h.name}; </span>
              )) : t.empty}
            </div>
          ))}
          {isStrictManager && holidayForm.policy_id && (
            <form style={formStyle} onSubmit={(e) => {
              e.preventDefault();
              run(() => createSlaHoliday(company.id, holidayForm.policy_id, {
                holiday_date: holidayForm.holiday_date,
                name: holidayForm.name,
              }));
            }}>
              <Field label={t.date}>
                <input type="date" required value={holidayForm.holiday_date}
                  onChange={(e) => setHolidayForm({
                    ...holidayForm, holiday_date: e.target.value })} />
              </Field>
              <Field label={t.holidayName}>
                <input required value={holidayForm.name}
                  onChange={(e) => setHolidayForm({
                    ...holidayForm, name: e.target.value })} />
              </Field>
              <button type="submit" disabled={busy}>{t.addHoliday}</button>
            </form>
          )}
          {isStrictManager && !policyForm && (
            <div><button type="button" onClick={() => setPolicyForm({
              name: "", priority: "normal", category: "*",
              customer_type: "*", first_response_minutes: "480",
              resolution_minutes: "2880", working_days: "1,2,3,4,5",
              work_start: "09:00", work_end: "17:00", timezone: "UTC",
            })}>{t.create}</button></div>)}
          {policyForm && isStrictManager && (
            <form style={formStyle} onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await createSlaPolicy(company.id, {
                  ...policyForm,
                  first_response_minutes:
                    Number(policyForm.first_response_minutes),
                  resolution_minutes: Number(policyForm.resolution_minutes),
                  working_days: policyForm.working_days.split(",")
                    .map((d) => Number(d.trim())).filter(Boolean),
                });
                setPolicyForm(null);
              });
            }}>
              <Field label={t.name}>
                <input required value={policyForm.name}
                  onChange={(e) => setPolicyForm({
                    ...policyForm, name: e.target.value })} />
              </Field>
              <Field label={t.priority}>
                <select value={policyForm.priority}
                  onChange={(e) => setPolicyForm({
                    ...policyForm, priority: e.target.value })}>
                  {enumOptions(TICKET_PRIORITIES)}
                </select>
              </Field>
              <Field label={t.category}>
                <select value={policyForm.category}
                  onChange={(e) => setPolicyForm({
                    ...policyForm, category: e.target.value })}>
                  <option value="*">*</option>
                  {enumOptions(TICKET_CATEGORIES)}
                </select>
              </Field>
              <Field label={t.customerType}>
                <select value={policyForm.customer_type}
                  onChange={(e) => setPolicyForm({
                    ...policyForm, customer_type: e.target.value })}>
                  <option value="*">*</option>
                  {enumOptions(CUSTOMER_TYPES)}
                </select>
              </Field>
              {[["first_response_minutes", t.firstResponse, "number"],
                ["resolution_minutes", t.resolutionMinutes, "number"],
                ["working_days", t.workingDays, "text"],
                ["work_start", t.workStart, "time"],
                ["work_end", t.workEnd, "time"],
                ["timezone", t.timezone, "text"]].map(([key, label, type]) => (
                <Field key={key} label={label}>
                  <input type={type} required value={policyForm[key]}
                    onChange={(e) => setPolicyForm({
                      ...policyForm, [key]: e.target.value })} />
                </Field>))}
              <button type="submit" disabled={busy}>{t.create}</button>
              <button type="button" onClick={() => setPolicyForm(null)}>
                {t.close}</button>
            </form>
          )}
        </div>
        <div style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.teams}</h3>
          <DataTable t={t} rows={data.teams} searchKeys={["code", "name"]}
            columns={[
              { key: "code", label: t.code },
              { key: "name", label: t.name },
              { key: "lead", label: t.agent,
                render: (x) => x.lead_user_id ?? "—" },
              { key: "status", label: t.status, render: (x) => (
                <Badge value={x.is_active ? "active" : "inactive"}
                  tone={x.is_active ? "ok" : "danger"} />) },
            ]} />
          {isStrictManager && !teamForm && (
            <div><button type="button" onClick={() => setTeamForm({
              code: "", name: "", lead_user_id: "",
            })}>{t.create}</button></div>)}
          {teamForm && isStrictManager && (
            <form style={formStyle} onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await createCustomerServiceTeam(company.id, clean({
                  ...teamForm,
                  lead_user_id: teamForm.lead_user_id
                    ? Number(teamForm.lead_user_id) : null,
                }));
                setTeamForm(null);
              });
            }}>
              <Field label={t.code}>
                <input required value={teamForm.code}
                  onChange={(e) => setTeamForm({
                    ...teamForm, code: e.target.value })} />
              </Field>
              <Field label={t.name}>
                <input required value={teamForm.name}
                  onChange={(e) => setTeamForm({
                    ...teamForm, name: e.target.value })} />
              </Field>
              <Field label={t.agentUserId}>
                <input type="number" value={teamForm.lead_user_id}
                  onChange={(e) => setTeamForm({
                    ...teamForm, lead_user_id: e.target.value })} />
              </Field>
              <button type="submit" disabled={busy}>{t.create}</button>
              <button type="button" onClick={() => setTeamForm(null)}>
                {t.close}</button>
            </form>
          )}
        </div>
      </div>
    );
  }

  // ---------------------------------------------------------- returns
  const [returnStatus, setReturnStatus] = useState("");
  const [returnForm, setReturnForm] = useState(null);
  const [warrantyForm, setWarrantyForm] = useState(null);
  const [selectedReturnId, setSelectedReturnId] = useState("");
  const [returnInputs, setReturnInputs] = useState({
    reason: "", warehouse_id: "", inspect_result: "pass",
    inspect_notes: "", return_number: "", refund_amount: "",
    refund_currency: "AED", invoice_id: "", credit_note_number: "",
  });

  function returnsTab() {
    const rows = returnStatus
      ? data.returns.filter((r) => r.status === returnStatus)
      : data.returns;
    const selected = data.returns.find((r) => r.id === selectedReturnId);
    const actionLabel = {
      authorize: t.authorize, reject: t.reject, receive: t.receive,
      inspect: t.inspect, verify: t.verify, "start-repair": t.startRepair,
      "approve-replacement": t.approveReplacement,
      "execute-return": t.executeReturn,
      "finance-approve-refund": t.financeApproveRefund,
      complete: t.complete, close: t.close, cancel: t.cancel,
    };
    const runReturnAction = (spec) => {
      const i = returnInputs;
      const payloads = {
        reject: { reason: i.reason },
        cancel: { reason: i.reason },
        receive: { warehouse_id: i.warehouse_id },
        inspect: { result: i.inspect_result, notes: i.inspect_notes || null },
        "execute-return": clean({
          return_number: i.return_number,
          refund_amount: i.refund_amount,
          refund_currency: i.refund_amount ? i.refund_currency : null,
        }),
        "finance-approve-refund": clean({
          invoice_id: i.invoice_id,
          credit_note_number: i.credit_note_number,
          refund_amount: i.refund_amount,
          refund_currency: i.refund_amount ? i.refund_currency : null,
        }),
        "approve-replacement": {},
      };
      return run(() => returnRequestAction(
        company.id, selected.id, spec.action, payloads[spec.action] || {}));
    };
    return (
      <div style={{ display: "grid", gap: 16 }}>
        <div style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.returnRequests}</h3>
          <div style={formStyle}>
            <Field label={t.status}>
              <select value={returnStatus}
                onChange={(e) => setReturnStatus(e.target.value)}>
                <option value="">{t.all}</option>
                {enumOptions(RETURN_STATUSES)}
              </select>
            </Field>
            {canCreate && !returnForm && (
              <button type="button" onClick={() => setReturnForm({
                request_number: `RET-${stamp()}`, request_type: "return",
                customer_id: "", item_id: "", warranty_id: "",
                quantity: "1", reason: "",
              })}>{t.create}</button>)}
          </div>
          {returnForm && canCreate && (
            <form style={formStyle} onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                const created = await createReturnRequest(
                  company.id, clean(returnForm));
                setReturnForm(null);
                if (created?.id) setSelectedReturnId(created.id);
              });
            }}>
              <Field label={t.number}>
                <input required value={returnForm.request_number}
                  onChange={(e) => setReturnForm({
                    ...returnForm, request_number: e.target.value })} />
              </Field>
              <Field label={t.requestType}>
                <select value={returnForm.request_type}
                  onChange={(e) => setReturnForm({
                    ...returnForm, request_type: e.target.value })}>
                  {enumOptions(RETURN_TYPES)}
                </select>
              </Field>
              <Field label={t.customer}>
                <select required value={returnForm.customer_id}
                  onChange={(e) => setReturnForm({
                    ...returnForm, customer_id: e.target.value })}>
                  <option value="">{t.choose}</option>
                  {options(data.customers, (c) => `${c.customer_code} — ${c.name}`)}
                </select>
              </Field>
              <Field label={t.item}>
                <select required value={returnForm.item_id}
                  onChange={(e) => setReturnForm({
                    ...returnForm, item_id: e.target.value })}>
                  <option value="">{t.choose}</option>
                  {options(data.items, (x) => `${x.sku} — ${x.name}`)}
                </select>
              </Field>
              <Field label={t.warranty}>
                <select value={returnForm.warranty_id}
                  onChange={(e) => setReturnForm({
                    ...returnForm, warranty_id: e.target.value })}>
                  <option value="">{t.choose}</option>
                  {options(data.warranties.filter(
                    (w) => !returnForm.customer_id
                      || w.customer_id === returnForm.customer_id),
                  (w) => w.warranty_number)}
                </select>
              </Field>
              <Field label={t.quantity}>
                <input type="number" step="any" min="0" required
                  value={returnForm.quantity}
                  onChange={(e) => setReturnForm({
                    ...returnForm, quantity: e.target.value })} />
              </Field>
              <Field label={t.reason}>
                <input required value={returnForm.reason}
                  onChange={(e) => setReturnForm({
                    ...returnForm, reason: e.target.value })} />
              </Field>
              <button type="submit" disabled={busy}>{t.create}</button>
              <button type="button" onClick={() => setReturnForm(null)}>
                {t.close}</button>
            </form>
          )}
          <DataTable t={t} rows={rows}
            searchKeys={["request_number", "request_type", "status",
              (r) => customerName(r.customer_id)]}
            columns={[
              { key: "number", label: t.number,
                render: (r) => r.request_number },
              { key: "type", label: t.requestType,
                render: (r) => humanize(r.request_type) },
              { key: "customer", label: t.customer,
                render: (r) => customerName(r.customer_id) },
              { key: "item", label: t.item,
                render: (r) => itemName(r.item_id) },
              { key: "quantity", label: t.quantity },
              { key: "status", label: t.status, render: (r) => (
                <Badge value={r.status} tone={statusTone(r.status)} />) },
              { key: "inspection", label: t.inspectionResult,
                render: (r) => humanize(r.inspection_result) },
              { key: "actions", label: t.actions, render: (r) => (
                <button type="button"
                  onClick={() => setSelectedReturnId(
                    selectedReturnId === r.id ? "" : r.id)}>
                  {t.details}</button>) },
            ]} />
          {selected && (
            <div style={{ display: "grid", gap: 8 }}>
              <KeyValues entries={[
                [t.reason, selected.reason],
                [t.inspectionResult, humanize(selected.inspection_result)],
                [t.refundAmount, selected.refund_amount
                  ? `${selected.refund_amount} ${selected.refund_currency || ""}`
                  : null],
                [t.warehouse, nameOf(data.warehouses, selected.warehouse_id,
                  (w) => `${w.warehouse_code} — ${w.name}`)],
              ]} />
              <div style={formStyle}>
                <Field label={t.reason}>
                  <input value={returnInputs.reason}
                    onChange={(e) => setReturnInputs({
                      ...returnInputs, reason: e.target.value })} />
                </Field>
                <Field label={t.warehouse}>
                  <select value={returnInputs.warehouse_id}
                    onChange={(e) => setReturnInputs({
                      ...returnInputs, warehouse_id: e.target.value })}>
                    <option value="">{t.choose}</option>
                    {options(data.warehouses,
                      (w) => `${w.warehouse_code} — ${w.name}`)}
                  </select>
                </Field>
                <Field label={t.inspectionResult}>
                  <select value={returnInputs.inspect_result}
                    onChange={(e) => setReturnInputs({
                      ...returnInputs, inspect_result: e.target.value })}>
                    {enumOptions(["pass", "fail"])}
                  </select>
                </Field>
                <Field label={t.returnNumber}>
                  <input value={returnInputs.return_number}
                    onChange={(e) => setReturnInputs({
                      ...returnInputs, return_number: e.target.value })} />
                </Field>
                <Field label={t.refundAmount}>
                  <input type="number" step="any" min="0"
                    value={returnInputs.refund_amount}
                    onChange={(e) => setReturnInputs({
                      ...returnInputs, refund_amount: e.target.value })} />
                </Field>
                <Field label={t.invoiceId}>
                  <input value={returnInputs.invoice_id}
                    onChange={(e) => setReturnInputs({
                      ...returnInputs, invoice_id: e.target.value })} />
                </Field>
                <Field label={t.creditNoteNumber}>
                  <input value={returnInputs.credit_note_number}
                    onChange={(e) => setReturnInputs({
                      ...returnInputs,
                      credit_note_number: e.target.value })} />
                </Field>
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {returnRequestActions(selected, userRole).map((spec) => (
                  <button key={spec.action} type="button"
                    disabled={busy
                      || (spec.reason === "required"
                        && !returnInputs.reason.trim())
                      || (spec.warehouse && !returnInputs.warehouse_id)
                      || (spec.financeRefund
                        && (!returnInputs.invoice_id
                          || !returnInputs.credit_note_number))}
                    onClick={() => runReturnAction(spec)}>
                    {actionLabel[spec.action] || humanize(spec.action)}
                  </button>))}
              </div>
            </div>
          )}
        </div>
        <div style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.warranties}</h3>
          {canCreate && !warrantyForm && (
            <div><button type="button" onClick={() => setWarrantyForm({
              warranty_number: `WAR-${stamp()}`, customer_id: "",
              item_id: "", serial_number: "",
              coverage_type: "parts_and_labor",
              start_date: new Date().toISOString().slice(0, 10),
              expiry_date: "",
            })}>{t.create}</button></div>)}
          {warrantyForm && canCreate && (
            <form style={formStyle} onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await createWarranty(company.id, clean(warrantyForm));
                setWarrantyForm(null);
              });
            }}>
              <Field label={t.number}>
                <input required value={warrantyForm.warranty_number}
                  onChange={(e) => setWarrantyForm({
                    ...warrantyForm, warranty_number: e.target.value })} />
              </Field>
              <Field label={t.customer}>
                <select required value={warrantyForm.customer_id}
                  onChange={(e) => setWarrantyForm({
                    ...warrantyForm, customer_id: e.target.value })}>
                  <option value="">{t.choose}</option>
                  {options(data.customers, (c) => `${c.customer_code} — ${c.name}`)}
                </select>
              </Field>
              <Field label={t.item}>
                <select required value={warrantyForm.item_id}
                  onChange={(e) => setWarrantyForm({
                    ...warrantyForm, item_id: e.target.value })}>
                  <option value="">{t.choose}</option>
                  {options(data.items, (x) => `${x.sku} — ${x.name}`)}
                </select>
              </Field>
              <Field label={t.coverage}>
                <select value={warrantyForm.coverage_type}
                  onChange={(e) => setWarrantyForm({
                    ...warrantyForm, coverage_type: e.target.value })}>
                  {enumOptions(WARRANTY_COVERAGES)}
                </select>
              </Field>
              {[["start_date", t.startDate], ["expiry_date", t.expiryDate]]
                .map(([key, label]) => (
                  <Field key={key} label={label}>
                    <input type="date" required value={warrantyForm[key]}
                      onChange={(e) => setWarrantyForm({
                        ...warrantyForm, [key]: e.target.value })} />
                  </Field>))}
              <button type="submit" disabled={busy}>{t.create}</button>
              <button type="button" onClick={() => setWarrantyForm(null)}>
                {t.close}</button>
            </form>
          )}
          <DataTable t={t} rows={data.warranties}
            searchKeys={["warranty_number", "status",
              (w) => customerName(w.customer_id)]}
            columns={[
              { key: "number", label: t.number,
                render: (w) => w.warranty_number },
              { key: "customer", label: t.customer,
                render: (w) => customerName(w.customer_id) },
              { key: "item", label: t.item,
                render: (w) => itemName(w.item_id) },
              { key: "coverage", label: t.coverage,
                render: (w) => humanize(w.coverage_type) },
              { key: "expiry", label: t.expiryDate,
                render: (w) => fmtDate(w.expiry_date) },
              { key: "status", label: t.status, render: (w) => (
                <><Badge value={w.status} tone={statusTone(w.status)} />
                  {w.is_covered_today
                    && <> <Badge value={t.coveredToday} tone="ok" /></>}</>) },
              { key: "actions", label: t.actions, render: (w) => (
                isManager && w.status === "active" ? (
                  <button type="button" disabled={busy}
                    onClick={() => run(() => voidWarranty(
                      company.id, w.id, returnInputs.reason || "Voided from UI"))}>
                    {t.void}</button>) : null) },
            ]} />
        </div>
      </div>
    );
  }

  // ---------------------------------------------------------- feedback
  const [feedbackForm, setFeedbackForm] = useState(null);
  const [trendGroup, setTrendGroup] = useState("month");

  function feedbackTab() {
    return (
      <div style={{ display: "grid", gap: 16 }}>
        {canCreate && !feedbackForm && (
          <div><button type="button" onClick={() => setFeedbackForm({
            customer_id: "", rating: "5", category: "", channel: "",
            comment: "",
          })}>{t.create}</button></div>)}
        {feedbackForm && canCreate && (
          <form style={formStyle} onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await createCustomerFeedback(company.id, clean({
                ...feedbackForm, rating: Number(feedbackForm.rating),
              }));
              setFeedbackForm(null);
            });
          }}>
            <Field label={t.customer}>
              <select required value={feedbackForm.customer_id}
                onChange={(e) => setFeedbackForm({
                  ...feedbackForm, customer_id: e.target.value })}>
                <option value="">{t.choose}</option>
                {options(data.customers, (c) => `${c.customer_code} — ${c.name}`)}
              </select>
            </Field>
            <Field label={t.rating}>
              <select value={feedbackForm.rating}
                onChange={(e) => setFeedbackForm({
                  ...feedbackForm, rating: e.target.value })}>
                {[1, 2, 3, 4, 5].map((n) => (
                  <option key={n} value={n}>{n}</option>))}
              </select>
            </Field>
            <Field label={t.category}>
              <input value={feedbackForm.category}
                onChange={(e) => setFeedbackForm({
                  ...feedbackForm, category: e.target.value })} />
            </Field>
            <Field label={t.comment}>
              <input value={feedbackForm.comment}
                onChange={(e) => setFeedbackForm({
                  ...feedbackForm, comment: e.target.value })} />
            </Field>
            <button type="submit" disabled={busy}>{t.create}</button>
            <button type="button" onClick={() => setFeedbackForm(null)}>
              {t.close}</button>
          </form>
        )}
        <DataTable t={t} rows={data.feedback}
          searchKeys={["category", "comment",
            (f) => customerName(f.customer_id)]}
          columns={[
            { key: "customer", label: t.customer,
              render: (f) => customerName(f.customer_id) },
            { key: "rating", label: t.rating },
            { key: "category", label: t.category },
            { key: "comment", label: t.comment },
            { key: "date", label: t.date,
              render: (f) => fmtDate(f.created_at) },
          ]} />
        <div style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.trends}</h3>
          <div style={formStyle}>
            <Field label={t.groupBy}>
              <select value={trendGroup}
                onChange={(e) => setTrendGroup(e.target.value)}>
                {enumOptions(["month", "category", "agent", "rating"])}
              </select>
            </Field>
            <button type="button" disabled={busy} onClick={async () => {
              setBusy(true); setError("");
              try {
                const trends = await getFeedbackTrends(company.id, trendGroup);
                setData((current) => ({ ...current, trends }));
              } catch (err) { setError(err.message || t.error); }
              finally { setBusy(false); }
            }}>{t.apply || t.refresh}</button>
          </div>
          {data.trends && (
            <>
              <p style={{ margin: 0 }}>
                {t.average}: {data.trends.overall_average ?? "—"}
                {" · "}{t.count}: {data.trends.overall_count}
              </p>
              <DataTable t={t} rows={data.trends.buckets || []}
                rowKey={(b) => b.key}
                columns={[
                  { key: "key", label: t.groupBy },
                  { key: "count", label: t.count },
                  { key: "average_rating", label: t.average },
                ]} />
            </>
          )}
        </div>
      </div>
    );
  }

  // ---------------------------------------------------------- profile
  const [profileCustomerId, setProfileCustomerId] = useState("");
  const [profile, setProfile] = useState(null);

  function profileTab() {
    return (
      <div style={{ display: "grid", gap: 16 }}>
        <form style={formStyle} onSubmit={async (e) => {
          e.preventDefault();
          if (!profileCustomerId) return;
          setBusy(true); setError("");
          try {
            setProfile(await getCustomerProfile(company.id, profileCustomerId));
          } catch (err) { setError(err.message || t.error); }
          finally { setBusy(false); }
        }}>
          <Field label={t.customer}>
            <select required value={profileCustomerId}
              onChange={(e) => setProfileCustomerId(e.target.value)}>
              <option value="">{t.selectCustomer}</option>
              {options(data.customers, (c) => `${c.customer_code} — ${c.name}`)}
            </select>
          </Field>
          <button type="submit" disabled={busy}>{t.details}</button>
        </form>
        {profile && (
          <div style={{ display: "grid", gap: 16 }}>
            <div style={cardStyle}>
              <h3 style={{ margin: 0 }}>
                {profile.customer.customer_code} — {profile.customer.name}
              </h3>
              <KeyValues entries={[
                [t.status, humanize(profile.customer.status)],
                ["Email", profile.customer.email],
                [t.feedbackAvg, profile.feedback_average],
                ...Object.entries(profile.counts || {}).map(
                  ([key, value]) => [humanize(key), value]),
              ]} />
              {profile.financials ? (
                <KeyValues entries={[
                  [t.creditLimit, profile.financials.credit_limit],
                  [t.invoiced, profile.financials.posted_invoice_total],
                  [t.outstanding, profile.financials.outstanding_balance],
                ]} />
              ) : (
                <p style={{ margin: 0, opacity: 0.75 }}>
                  {t.financeRestricted}</p>)}
            </div>
            {[
              [t.orders, profile.sales_orders, "order_number"],
              [t.invoices, profile.invoices, "invoice_number"],
              [t.deliveries, profile.deliveries, "delivery_number"],
              [t.tickets, profile.tickets, "ticket_number"],
              [t.complaints, profile.complaints, "complaint_number"],
              [t.returnRequests, profile.return_requests, "request_number"],
              [t.warranties, profile.warranties, "warranty_number"],
            ].map(([label, rows, numberKey]) => (
              <div key={label} style={cardStyle}>
                <h3 style={{ margin: 0 }}>{label} ({(rows || []).length})</h3>
                <DataTable t={t} rows={rows || []} pageSize={5}
                  columns={[
                    { key: "number", label: t.number,
                      render: (r) => r[numberKey] },
                    { key: "status", label: t.status, render: (r) => (
                      <Badge value={r.status}
                        tone={statusTone(r.status)} />) },
                    ...(canViewFinance ? [{
                      key: "amount", label: t.invoiced,
                      render: (r) => r.total_amount ?? "—",
                    }] : []),
                  ]} />
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  const tabs = [
    { id: "dashboard", label: t.dashboard },
    { id: "tickets", label: t.tickets },
    { id: "complaints", label: t.complaints },
    { id: "sla", label: t.sla },
    { id: "returns", label: t.returns },
    { id: "feedback", label: t.feedback },
    { id: "profile", label: t.profile },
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
          {tab === "dashboard" && dashboardTab()}
          {tab === "tickets" && ticketsTab()}
          {tab === "complaints" && complaintsTab()}
          {tab === "sla" && slaTab()}
          {tab === "returns" && returnsTab()}
          {tab === "feedback" && feedbackTab()}
          {tab === "profile" && profileTab()}
        </>
      )}
    </section>
  );
}

function TicketDetail({
  company, t, ticketId, teams, customerName, canUpdate,
  isStrictManager, canSeeInternal, onChanged, onClose,
}) {
  const [ticket, setTicket] = useState(null);
  const [communications, setCommunications] = useState([]);
  const [timeline, setTimeline] = useState([]);
  const [tasks, setTasks] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [customerView, setCustomerView] = useState(false);
  const [reason, setReason] = useState("");
  const [resolutionSummary, setResolutionSummary] = useState("");
  const [assignForm, setAssignForm] = useState({
    assigned_agent_user_id: "", team_id: "",
  });
  const [commForm, setCommForm] = useState({
    kind: "customer_message", body: "", subject: "",
  });
  const [taskForm, setTaskForm] = useState({ title: "", due_at: "" });
  const [editForm, setEditForm] = useState(null);

  const load = useCallback(async () => {
    setBusy(true); setError("");
    try {
      const [timelineData, commRows, taskRows] = await Promise.all([
        getTicketTimeline(company.id, ticketId),
        listTicketCommunications(company.id, ticketId,
          customerView ? { customer_view: true } : {}),
        listTicketTasks(company.id, ticketId).catch(() => []),
      ]);
      setTicket(timelineData.ticket);
      setTimeline(timelineData.timeline || []);
      setCommunications(commRows || []);
      setTasks(taskRows || []);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }, [company.id, ticketId, customerView]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load(); }, [load]);

  async function run(action) {
    setBusy(true); setError(""); setNotice("");
    try {
      await action();
      setNotice(t.saved);
      setReason("");
      await load();
      onChanged?.();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }

  if (!ticket) {
    return (
      <div style={cardStyle}>
        {error ? <div role="alert">{error}</div>
          : <p role="status">{t.loading}</p>}
        <button type="button" onClick={onClose}>{t.close}</button>
      </div>
    );
  }

  const transitions = canUpdate
    ? (TICKET_TRANSITIONS[ticket.status] || []) : [];
  const isInternal = (comm) => comm.visibility === "internal"
    || comm.kind === "internal_note";

  return (
    <div style={{ ...cardStyle, gap: 16 }}>
      <header style={{
        display: "flex", justifyContent: "space-between",
        flexWrap: "wrap", gap: 8,
      }}>
        <h3 style={{ margin: 0 }}>
          {ticket.ticket_number} — {ticket.subject}{" "}
          <Badge value={ticket.status} tone={statusTone(ticket.status)} />{" "}
          <Badge value={ticket.sla_status}
            tone={statusTone(ticket.sla_status)} />
        </h3>
        <button type="button" onClick={onClose}>{t.close}</button>
      </header>
      {error && <div role="alert">{error}</div>}
      {notice && <div role="status">{notice}</div>}
      <KeyValues entries={[
        [t.customer, customerName(ticket.customer_id)],
        [t.category, humanize(ticket.category)],
        [t.priority, humanize(ticket.priority)],
        [t.channel, humanize(ticket.channel)],
        [t.agent, ticket.assigned_agent_user_id],
        [t.team, nameOf(teams, ticket.team_id,
          (x) => `${x.code} — ${x.name}`)],
        [t.firstDue, fmtDateTime(ticket.first_response_due_at)],
        [t.resolutionDue, fmtDateTime(ticket.resolution_due_at)],
        [t.escalation, ticket.escalation_level],
        [t.reopenCount, ticket.reopen_count],
        [t.description, ticket.description],
        [t.resolutionSummary, ticket.resolution_summary],
      ]} />

      {canUpdate && (
        <div style={{ display: "grid", gap: 8 }}>
          <div style={formStyle}>
            <Field label={t.reason}>
              <input value={reason}
                onChange={(e) => setReason(e.target.value)} />
            </Field>
            <Field label={t.resolutionSummary}>
              <input value={resolutionSummary}
                onChange={(e) => setResolutionSummary(e.target.value)} />
            </Field>
            {transitions.map((target) => (
              <button key={target} type="button"
                disabled={busy
                  || (target === "assigned"
                    && !ticket.assigned_agent_user_id)
                  || (target === "resolved" && !resolutionSummary.trim())}
                onClick={() => run(() => serviceTicketAction(
                  company.id, ticket.id, "transition", {
                    to_status: target,
                    reason: reason || null,
                    resolution_summary: target === "resolved"
                      ? resolutionSummary : null,
                  }))}>
                {humanize(target)}
              </button>))}
            {["resolved", "closed"].includes(ticket.status) && (
              <button type="button" disabled={busy || !reason.trim()}
                onClick={() => run(() => serviceTicketAction(
                  company.id, ticket.id, "reopen", { reason }))}>
                {t.reopen}</button>)}
            {isStrictManager
              && !["resolved", "closed"].includes(ticket.status) && (
              <button type="button" disabled={busy || !reason.trim()}
                onClick={() => run(() => serviceTicketAction(
                  company.id, ticket.id, "sla/reset", { reason }))}>
                {t.resetSla}</button>)}
          </div>
          <form style={formStyle} onSubmit={(e) => {
            e.preventDefault();
            run(() => serviceTicketAction(company.id, ticket.id, "assign", {
              assigned_agent_user_id:
                Number(assignForm.assigned_agent_user_id),
              team_id: assignForm.team_id || null,
            }));
          }}>
            <Field label={t.agentUserId}>
              <input type="number" required
                value={assignForm.assigned_agent_user_id}
                onChange={(e) => setAssignForm({
                  ...assignForm,
                  assigned_agent_user_id: e.target.value })} />
            </Field>
            <Field label={t.team}>
              <select value={assignForm.team_id}
                onChange={(e) => setAssignForm({
                  ...assignForm, team_id: e.target.value })}>
                <option value="">{t.choose}</option>
                {teams.map((team) => (
                  <option key={team.id} value={team.id}>
                    {team.code} — {team.name}</option>))}
              </select>
            </Field>
            <button type="submit" disabled={busy}>{t.assign}</button>
            {!editForm && (
              <button type="button" onClick={() => setEditForm({
                subject: ticket.subject, category: ticket.category,
                priority: ticket.priority,
              })}>{t.details}</button>)}
          </form>
          {editForm && (
            <form style={formStyle} onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await updateServiceTicket(company.id, ticket.id, editForm);
                setEditForm(null);
              });
            }}>
              <Field label={t.subject}>
                <input required value={editForm.subject}
                  onChange={(e) => setEditForm({
                    ...editForm, subject: e.target.value })} />
              </Field>
              <Field label={t.category}>
                <select value={editForm.category}
                  onChange={(e) => setEditForm({
                    ...editForm, category: e.target.value })}>
                  {TICKET_CATEGORIES.map((c) => (
                    <option key={c} value={c}>{humanize(c)}</option>))}
                </select>
              </Field>
              <Field label={t.priority}>
                <select value={editForm.priority}
                  onChange={(e) => setEditForm({
                    ...editForm, priority: e.target.value })}>
                  {TICKET_PRIORITIES.map((p) => (
                    <option key={p} value={p}>{humanize(p)}</option>))}
                </select>
              </Field>
              <button type="submit" disabled={busy}>{t.saved}</button>
              <button type="button" onClick={() => setEditForm(null)}>
                {t.close}</button>
            </form>
          )}
        </div>
      )}

      <div>
        <h4 style={{ margin: "0 0 8px" }}>{t.communications}</h4>
        {canSeeInternal && (
          <label style={{ display: "block", marginBottom: 8 }}>
            <input type="checkbox" checked={customerView}
              onChange={(e) => setCustomerView(e.target.checked)} />
            {" "}{t.customerView}
          </label>)}
        <div style={{ display: "grid", gap: 8 }}>
          {communications.map((comm) => (
            <div key={comm.id} style={{
              ...cardStyle,
              borderInlineStart: isInternal(comm)
                ? "4px solid #b26a00" : "4px solid #1e7d32",
            }}>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <Badge value={isInternal(comm)
                  ? t.internalNote : t.customerVisible}
                  tone={isInternal(comm) ? "warn" : "ok"} />
                <span>{humanize(comm.kind)}</span>
                <span style={{ opacity: 0.75 }}>
                  {fmtDateTime(comm.occurred_at)}</span>
                {comm.delivery_status === "not_sent_by_system" && (
                  <Badge value={t.notSent} tone="warn" />)}
              </div>
              {comm.subject && <strong>{comm.subject}</strong>}
              <p style={{ margin: 0, whiteSpace: "pre-wrap" }}>{comm.body}</p>
            </div>
          ))}
          {!communications.length && <p style={{ margin: 0 }}>{t.empty}</p>}
        </div>
        {canUpdate && (
          <form style={{ ...formStyle, marginTop: 8 }} onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await createTicketCommunication(company.id, ticket.id, {
                kind: commForm.kind,
                body: commForm.body,
                subject: commForm.subject || null,
                visibility: commForm.kind === "internal_note"
                  ? "internal" : "customer",
              });
              setCommForm({ ...commForm, body: "", subject: "" });
            });
          }}>
            <Field label={t.kind}>
              <select value={commForm.kind}
                onChange={(e) => setCommForm({
                  ...commForm, kind: e.target.value })}>
                {COMMUNICATION_KINDS.map((kind) => (
                  <option key={kind} value={kind}>
                    {kind === "internal_note"
                      ? t.internalNote : humanize(kind)}
                  </option>))}
              </select>
            </Field>
            <Field label={t.subject}>
              <input value={commForm.subject}
                onChange={(e) => setCommForm({
                  ...commForm, subject: e.target.value })} />
            </Field>
            <Field label={t.body}>
              <input required value={commForm.body}
                onChange={(e) => setCommForm({
                  ...commForm, body: e.target.value })} />
            </Field>
            <button type="submit" disabled={busy}>
              {t.addCommunication}</button>
          </form>
        )}
      </div>

      <div>
        <h4 style={{ margin: "0 0 8px" }}>{t.tasks}</h4>
        <DataTable t={t} rows={tasks}
          columns={[
            { key: "title", label: t.subject },
            { key: "status", label: t.status, render: (x) => (
              <Badge value={x.status} tone={statusTone(x.status)} />) },
            { key: "due", label: t.dueAt,
              render: (x) => fmtDateTime(x.due_at) },
            { key: "actions", label: t.actions, render: (x) => (
              canUpdate && x.status === "open" ? (
                <button type="button" disabled={busy}
                  onClick={() => run(() => completeTicketTask(
                    company.id, x.id))}>{t.complete}</button>) : null) },
          ]} />
        {canUpdate && (
          <form style={{ ...formStyle, marginTop: 8 }} onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await createTicketTask(company.id, ticket.id, {
                title: taskForm.title,
                due_at: taskForm.due_at
                  ? new Date(taskForm.due_at).toISOString() : null,
              });
              setTaskForm({ title: "", due_at: "" });
            });
          }}>
            <Field label={t.subject}>
              <input required value={taskForm.title}
                onChange={(e) => setTaskForm({
                  ...taskForm, title: e.target.value })} />
            </Field>
            <Field label={t.dueAt}>
              <input type="datetime-local" value={taskForm.due_at}
                onChange={(e) => setTaskForm({
                  ...taskForm, due_at: e.target.value })} />
            </Field>
            <button type="submit" disabled={busy}>{t.addTask}</button>
          </form>
        )}
      </div>

      <div>
        <h4 style={{ margin: "0 0 8px" }}>{t.timeline}</h4>
        <ul style={{ margin: 0, paddingInlineStart: 18 }}>
          {timeline.map((entry, index) => (
            <li key={`${entry.type}-${entry.id || index}`}>
              {fmtDateTime(entry.at)} — {humanize(
                entry.event_type || entry.kind || entry.title || entry.type)}
              {entry.from_status && entry.to_status
                ? ` (${humanize(entry.from_status)} → ${humanize(entry.to_status)})`
                : ""}
              {entry.visibility === "internal"
                && <> <Badge value={t.internalNote} tone="warn" /></>}
            </li>
          ))}
          {!timeline.length && <li>{t.empty}</li>}
        </ul>
      </div>
    </div>
  );
}
