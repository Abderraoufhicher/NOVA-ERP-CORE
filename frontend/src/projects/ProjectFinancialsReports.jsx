import React, { useState } from "react";
import {
  getProjectFinancials, getProjectProfitability, listProjectReports,
  getProjectReport, downloadProjectReportCsv, listProjects,
  listMaterialRequests, getMaterialTraceability, listPhases,
  listDocuments, uploadDocument, downloadDocument, deleteDocument,
  listNotes, createNote, updateNote, deleteNote, getProjectHistory,
  getProjectTimeline,
} from "../services/projects";
import {
  COST_CATEGORIES, DOCUMENT_TYPES, PROJECT_STATUSES, REPORT_NAMES,
  PROJECT_PROFIT_ROLES, PROJECT_MANAGE_ROLES, hasRole, cleanPayload,
  fmtMoney,
} from "./projectHelpers";
import { enumLabel } from "./projectLabels";
import {
  useAsync, useAction, Notices, StatusBadge, SortableTable,
  ConfirmDialog, SelectField, Field, cardStyle, formStyle,
  fmtDate, fmtDateTime, namedOptions, saveBlob, optional, Bar,
} from "./shared";
import { Metric, KeyValues } from "../OperationsShared";
import { TraceabilityView } from "./ProjectMaterialRequests";

const STAGES = ["requested", "committed", "committed_remaining",
  "received", "invoiced", "paid", "actual", "forecast_at_completion",
  "outstanding", "paid_total"];
const STAGE_LABELS = {
  requested: "requested", committed: "committed",
  committed_remaining: "committedRemaining", received: "received",
  invoiced: "invoiced", paid: "paid", actual: "actual",
  forecast_at_completion: "forecast", outstanding: "outstanding",
  paid_total: "paid",
};

function DocumentsTables({ t, documents, currency, suppliers }) {
  const supplierName = (id) => suppliers?.find(
    (row) => row.id === id)?.name || (id ? id.slice(0, 8) : "—");
  const sections = [
    [t.materialRequests, documents?.purchase_requests, [
      { key: "request_number", label: t.requestNumber },
      { key: "status", label: t.status,
        render: (row) => <StatusBadge t={t} value={row.status} /> },
      { key: "estimated_value", label: t.total,
        render: (row) => fmtMoney(row.estimated_value, currency) },
    ]],
    [t.purchaseOrders, documents?.purchase_orders, [
      { key: "po_number", label: t.poNumber },
      { key: "kind", label: t.kind },
      { key: "supplier_id", label: t.supplier, sortable: false,
        render: (row) => supplierName(row.supplier_id) },
      { key: "status", label: t.status,
        render: (row) => <StatusBadge t={t} value={row.status} /> },
      { key: "total_amount", label: t.total,
        render: (row) => fmtMoney(row.total_amount, row.currency) },
    ]],
    [t.goodsReceipts, documents?.receipts, [
      { key: "receipt_number", label: t.requestNumber },
      { key: "po_number", label: t.poNumber },
      { key: "kind", label: t.kind },
      { key: "status", label: t.status,
        render: (row) => <StatusBadge t={t} value={row.status} /> },
      { key: "received_at", label: t.date,
        render: (row) => fmtDate(row.received_at) },
      { key: "value", label: t.total,
        render: (row) => fmtMoney(row.value, row.currency) },
    ]],
    [t.supplierInvoices, documents?.ap_invoices, [
      { key: "invoice_number", label: t.requestNumber },
      { key: "supplier_id", label: t.supplier, sortable: false,
        render: (row) => supplierName(row.supplier_id) },
      { key: "status", label: t.status,
        render: (row) => <StatusBadge t={t} value={row.status} /> },
      { key: "total_amount", label: t.total,
        render: (row) => fmtMoney(row.total_amount, row.currency) },
    ]],
    [t.payments, documents?.ap_payments, [
      { key: "payment_date", label: t.date,
        render: (row) => fmtDate(row.payment_date) },
      { key: "status", label: t.status,
        render: (row) => <StatusBadge t={t} value={row.status} /> },
      { key: "amount", label: t.amount,
        render: (row) => fmtMoney(row.amount, row.currency) },
      { key: "external_payment_reference", label: t.documentReference },
    ]],
    [t.expenses, documents?.project_expenses, [
      { key: "expense_number", label: t.expenseNumber },
      { key: "status", label: t.status,
        render: (row) => <StatusBadge t={t} value={row.status} /> },
      { key: "total_amount", label: t.total,
        render: (row) => fmtMoney(row.total_amount, row.currency) },
    ]],
    [t.labor, documents?.labor_entries, [
      { key: "work_date", label: t.workDate,
        render: (row) => fmtDate(row.work_date) },
      { key: "status", label: t.status,
        render: (row) => <StatusBadge t={t} value={row.status} /> },
      { key: "amount", label: t.total,
        render: (row) => fmtMoney(row.amount, row.currency) },
    ]],
  ];
  return (
    <div style={{ display: "grid", gap: 12 }}>
      {sections.map(([label, rows, columns]) => (
        <div key={label}>
          <h4 style={{ margin: "0 0 4px" }}>{label} ({(rows || []).length})</h4>
          <SortableTable t={t} rows={rows || []} columns={columns}
            searchKeys={columns.map((column) => column.key)} />
        </div>
      ))}
    </div>
  );
}

export function ProjectFinancials({ company, t, userRole, project,
  suppliers }) {
  const canProfit = hasRole(PROJECT_PROFIT_ROLES, userRole);
  const state = useAsync(async () => {
    const financials = await getProjectFinancials(company.id, project.id);
    const profitability = canProfit
      ? await optional(
        () => getProjectProfitability(company.id, project.id))
      : { rows: null };
    return { financials, profitability: profitability.rows };
  }, [company.id, project.id, canProfit]);
  const financials = state.data?.financials;
  const costs = financials?.costs || {};
  const currency = costs.currency || project.currency;
  const profit = state.data?.profitability;

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <Notices t={t} loading={state.loading} error={state.error} />
      <h3 style={{ margin: 0 }}>{t.costStages}</h3>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
        {STAGES.map((stage) => (
          <Metric key={stage} label={t[STAGE_LABELS[stage]]}
            value={fmtMoney(costs[stage], currency)}
            hint={stage === "actual"
              ? `${t.actualSource}: ${costs.actual_source || "—"}`
              : undefined} />
        ))}
        <Metric label={t.approvedBudget}
          value={fmtMoney(financials?.budget?.approved_budget, currency)} />
        <Metric label={t.remaining}
          value={fmtMoney(financials?.budget?.remaining, currency)} />
        <Metric label={t.variance}
          value={fmtMoney(costs.budget_variance, currency)} />
        <Metric label={t.utilization}
          value={costs.budget_utilization_percent ?? "—"} />
      </div>
      {(costs.alerts || []).length > 0 && (
        <div role="alert" style={{ color: "#b26a00" }}>
          {t.alerts}: {costs.alerts
            .map((alert) => enumLabel(t, "alert", alert)).join(", ")}
        </div>
      )}
      <h3 style={{ margin: 0 }}>{t.actualComponents}</h3>
      <KeyValues entries={Object.entries(costs.actual_components || {})
        .map(([key, value]) => [
          enumLabel(t, "cat", key) === key.replaceAll("_", " ")
            ? key.replaceAll("_", " ") : enumLabel(t, "cat", key),
          fmtMoney(value, currency),
        ])} />
      <h3 style={{ margin: 0 }}>{t.byCategory}</h3>
      <SortableTable t={t}
        rows={COST_CATEGORIES.map((category) => ({
          category,
          estimated: costs.estimated_by_category?.[category],
          budget: costs.budget_by_category?.[category],
          committed: costs.committed_by_category?.[category],
          actual: costs.actual_by_category?.[category],
        }))}
        rowKey={(row) => row.category} searchKeys={["category"]}
        columns={[
          { key: "category", label: t.category,
            render: (row) => enumLabel(t, "cat", row.category) },
          { key: "estimated", label: t.estimatedCost,
            render: (row) => fmtMoney(row.estimated, currency) },
          { key: "budget", label: t.budget,
            render: (row) => fmtMoney(row.budget, currency) },
          { key: "committed", label: t.committed,
            render: (row) => fmtMoney(row.committed, currency) },
          { key: "actual", label: t.actual,
            render: (row) => fmtMoney(row.actual, currency) },
        ]} />
      {canProfit && profit && (
        <>
          <h3 style={{ margin: 0 }}>{t.rep_profitability}</h3>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
            <Metric label={t.revenue}
              value={fmtMoney(profit.revenue, currency)} />
            <Metric label={t.actual}
              value={fmtMoney(profit.actual_cost, currency)} />
            <Metric label={t.profit}
              value={fmtMoney(profit.profit, currency)} />
            <Metric label={t.margin} value={profit.margin_percent ?? "—"} />
          </div>
        </>
      )}
      {!canProfit && <p>{t.profitRestricted}</p>}
      <h3 style={{ margin: 0 }}>{t.sourceDocuments}</h3>
      <DocumentsTables t={t} documents={financials?.documents}
        currency={currency} suppliers={suppliers} />
    </div>
  );
}

// Procurement tracking: POs / receipts / supplier invoices from the
// financials source documents (financial roles) plus per-request
// traceability (all project readers, amounts redacted server-side).
export function ProjectProcurement({ company, t, userRole, project,
  suppliers, canSeeFinancials }) {
  const state = useAsync(async () => {
    const [requests, financials] = await Promise.all([
      listMaterialRequests(company.id, project.id).catch(() => []),
      canSeeFinancials
        ? optional(() => getProjectFinancials(company.id, project.id))
        : Promise.resolve({ rows: null }),
    ]);
    return { requests, financials: financials.rows };
  }, [company.id, project.id, canSeeFinancials]);
  const action = useAction(t, null);
  const [trace, setTrace] = useState(null);
  const [traceFor, setTraceFor] = useState(null);

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <Notices t={t} loading={state.loading}
        error={state.error || action.error} success={action.success} />
      {state.data?.financials ? (
        <DocumentsTables t={t}
          documents={state.data.financials.documents}
          currency={project.currency} suppliers={suppliers} />
      ) : (
        <p>{t.financialsRestricted}</p>
      )}
      <h3 style={{ margin: 0 }}>{t.traceability}</h3>
      <SortableTable t={t} rows={state.data?.requests || []}
        searchKeys={["request_number", "status"]}
        columns={[
          { key: "request_number", label: t.requestNumber },
          { key: "status", label: t.status,
            render: (row) => <StatusBadge t={t} value={row.status} /> },
          { key: "transferred_at", label: t.transferred,
            render: (row) => (row.transferred_at ? t.yes : t.no) },
          { key: "actions", label: t.actions, sortable: false,
            render: (row) => (
              <button type="button" disabled={action.busy}
                onClick={() => action.run(async () => {
                  setTraceFor(row.request_number);
                  setTrace(await getMaterialTraceability(
                    company.id, project.id, row.id));
                })}>{t.traceability}</button>
            ) },
        ]} />
      {trace && (
        <div style={cardStyle}>
          <h4 style={{ margin: 0 }}>{traceFor}</h4>
          <TraceabilityView t={t} data={trace} />
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------ reports
export function ProjectReports({ company, t, userRole, suppliers }) {
  const canProfit = hasRole(PROJECT_PROFIT_ROLES, userRole);
  const state = useAsync(async () => {
    const [catalog, projects] = await Promise.all([
      listProjectReports(company.id),
      optional(() => listProjects(company.id)),
    ]);
    return { catalog, projects: projects.rows };
  }, [company.id]);
  const action = useAction(t, null);
  const [reportName, setReportName] = useState("budget_vs_actual");
  const [filters, setFilters] = useState({
    project_id: "", status: "", date_from: "", date_to: "",
    supplier_id: "", category: "", phase_id: "", department: "",
  });
  const [result, setResult] = useState(null);
  const [phases, setPhases] = useState([]);
  const reportNames = (state.data?.catalog?.reports || REPORT_NAMES)
    .filter((name) => name !== "profitability" || canProfit);
  const rows = result?.rows || result?.data || (Array.isArray(result)
    ? result : []);
  const columns = rows.length
    ? Object.keys(rows[0]).map((key) => ({
      key, label: key.replaceAll("_", " "),
      render: (row) => (row[key] === null || row[key] === undefined
        ? "—" : String(row[key])),
    })) : [];

  async function loadPhases(projectId) {
    setFilters((prev) => ({ ...prev, project_id: projectId, phase_id: "" }));
    if (!projectId) { setPhases([]); return; }
    const resultPhases = await optional(
      () => listPhases(company.id, projectId));
    setPhases(resultPhases.rows);
  }

  const params = () => cleanPayload(filters);

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <Notices t={t} loading={state.loading}
        error={state.error || action.error} success={action.success} />
      <div style={formStyle}>
        <SelectField label={t.reports} includeEmpty={false}
          value={reportName} onChange={setReportName}
          options={reportNames.map((name) => ({
            value: name, label: enumLabel(t, "rep", name),
          }))} />
        <SelectField label={t.project} value={filters.project_id}
          onChange={loadPhases}
          options={(state.data?.projects || []).map((project) => ({
            value: project.id,
            label: `${project.project_code} — ${project.name}`,
          }))} emptyLabel={t.all} />
        <SelectField label={t.status} value={filters.status}
          onChange={(value) => setFilters({ ...filters, status: value })}
          options={PROJECT_STATUSES.map((status) => ({
            value: status, label: enumLabel(t, "st", status),
          }))} emptyLabel={t.all} />
        <Field label={t.dateFrom}>
          <input type="date" value={filters.date_from}
            onChange={(e) => setFilters(
              { ...filters, date_from: e.target.value })} /></Field>
        <Field label={t.dateTo}>
          <input type="date" value={filters.date_to}
            onChange={(e) => setFilters(
              { ...filters, date_to: e.target.value })} /></Field>
        <SelectField label={t.supplier} value={filters.supplier_id}
          onChange={(value) => setFilters(
            { ...filters, supplier_id: value })}
          options={namedOptions(suppliers, (row) => row.name)}
          emptyLabel={t.all} />
        <SelectField label={t.category} value={filters.category}
          onChange={(value) => setFilters(
            { ...filters, category: value })}
          options={COST_CATEGORIES.map((category) => ({
            value: category, label: enumLabel(t, "cat", category),
          }))} emptyLabel={t.all} />
        <SelectField label={t.phase} value={filters.phase_id}
          onChange={(value) => setFilters(
            { ...filters, phase_id: value })}
          options={phases.map((phase) => ({
            value: phase.id, label: `${phase.code} — ${phase.name}`,
          }))} emptyLabel={t.all} />
        <Field label={t.department}>
          <input value={filters.department}
            onChange={(e) => setFilters(
              { ...filters, department: e.target.value })} /></Field>
        <button type="button" disabled={action.busy}
          onClick={() => action.run(async () => {
            setResult(await getProjectReport(
              company.id, reportName, params()));
          })}>{t.runReport}</button>
        <button type="button" disabled={action.busy}
          onClick={() => action.run(async () => {
            const blob = await downloadProjectReportCsv(
              company.id, reportName, params());
            saveBlob(blob, `${reportName}.csv`);
          })}>{t.exportCsv}</button>
      </div>
      {result && (
        <SortableTable t={t} rows={rows} columns={columns}
          rowKey={(row, index) => row.id || index}
          searchKeys={columns.map((column) => column.key)} />
      )}
    </div>
  );
}

// ------------------------------------------------- documents / notes
export function ProjectDocumentsNotes({ company, t, userRole, project }) {
  const canManage = hasRole(PROJECT_MANAGE_ROLES, userRole);
  const state = useAsync(async () => {
    const [documents, notes, phases] = await Promise.all([
      listDocuments(company.id, project.id),
      listNotes(company.id, project.id),
      listPhases(company.id, project.id).catch(() => []),
    ]);
    return { documents, notes, phases };
  }, [company.id, project.id]);
  const action = useAction(t, state.refresh);
  const [docForm, setDocForm] = useState({
    title: "", document_type: "other", version: "", phase_id: "",
    notes: "",
  });
  const [docFile, setDocFile] = useState(null);
  const [noteForm, setNoteForm] = useState(
    { body: "", phase_id: "", is_pinned: false });
  const [editingNote, setEditingNote] = useState(null);
  const [confirmDelete, setConfirmDelete] = useState(null);
  const phases = state.data?.phases || [];

  async function submitDocument(event) {
    event.preventDefault();
    if (!docFile) { action.setError(t.errFile); return; }
    if (!docForm.title.trim()) { action.setError(t.errRequired); return; }
    const result = await action.run(() => uploadDocument(
      company.id, project.id, cleanPayload(docForm), docFile));
    if (result) {
      setDocForm({ title: "", document_type: "other", version: "",
        phase_id: "", notes: "" });
      setDocFile(null);
    }
  }

  async function submitNote(event) {
    event.preventDefault();
    if (!noteForm.body.trim()) { action.setError(t.errRequired); return; }
    const payload = cleanPayload(noteForm);
    payload.is_pinned = noteForm.is_pinned;
    const result = await action.run(() => (editingNote
      ? updateNote(company.id, project.id, editingNote.id, {
        body: noteForm.body, is_pinned: noteForm.is_pinned,
      })
      : createNote(company.id, project.id, payload)));
    if (result) {
      setNoteForm({ body: "", phase_id: "", is_pinned: false });
      setEditingNote(null);
    }
  }

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <Notices t={t} loading={state.loading}
        error={state.error || action.error} success={action.success} />
      <h3 style={{ margin: 0 }}>{t.documentsNotes}</h3>
      <SortableTable t={t} rows={state.data?.documents || []}
        searchKeys={["title", "original_filename", "document_type"]}
        columns={[
          { key: "title", label: t.titleField },
          { key: "document_type", label: t.documentType,
            render: (row) => enumLabel(t, "doc", row.document_type) },
          { key: "version", label: t.version },
          { key: "original_filename", label: t.file },
          { key: "file_size", label: t.amount,
            render: (row) => `${row.file_size} B` },
          { key: "created_at", label: t.date,
            render: (row) => fmtDateTime(row.created_at) },
          { key: "actions", label: t.actions, sortable: false,
            render: (row) => (
              <span style={{ display: "flex", gap: 6 }}>
                <button type="button" disabled={action.busy}
                  onClick={() => action.run(async () => {
                    const blob = await downloadDocument(
                      company.id, project.id, row.id);
                    saveBlob(blob, row.original_filename);
                  })}>{t.download}</button>
                {canManage && (
                  <button type="button" disabled={action.busy}
                    onClick={() => setConfirmDelete(
                      { kind: "document", row })}>{t.delete}</button>
                )}
              </span>
            ) },
        ]} />
      <form onSubmit={submitDocument} style={cardStyle}>
        <div style={formStyle}>
          <Field label={t.titleField}>
            <input required value={docForm.title}
              onChange={(e) => setDocForm(
                { ...docForm, title: e.target.value })} /></Field>
          <SelectField label={t.documentType} includeEmpty={false}
            value={docForm.document_type}
            onChange={(value) => setDocForm(
              { ...docForm, document_type: value })}
            options={DOCUMENT_TYPES.map((type) => ({
              value: type, label: enumLabel(t, "doc", type),
            }))} />
          <Field label={t.version}>
            <input value={docForm.version}
              onChange={(e) => setDocForm(
                { ...docForm, version: e.target.value })} /></Field>
          <SelectField label={t.phase} value={docForm.phase_id}
            onChange={(value) => setDocForm(
              { ...docForm, phase_id: value })}
            options={phases.map((phase) => ({
              value: phase.id, label: `${phase.code} — ${phase.name}`,
            }))} emptyLabel={t.choose} />
          <Field label={t.notes}>
            <input value={docForm.notes}
              onChange={(e) => setDocForm(
                { ...docForm, notes: e.target.value })} /></Field>
          <Field label={t.file}>
            <input type="file" required
              onChange={(e) => setDocFile(e.target.files?.[0])} /></Field>
          <button type="submit" disabled={action.busy}>{t.upload}</button>
        </div>
      </form>

      <h3 style={{ margin: 0 }}>{t.notes}</h3>
      <SortableTable t={t} rows={state.data?.notes || []}
        searchKeys={["body"]}
        columns={[
          { key: "is_pinned", label: t.pinned,
            render: (row) => (row.is_pinned ? t.yes : t.no) },
          { key: "body", label: t.noteBody },
          { key: "phase_id", label: t.phase, sortable: false,
            render: (row) => phases.find(
              (phase) => phase.id === row.phase_id)?.name || "—" },
          { key: "created_at", label: t.date,
            render: (row) => fmtDateTime(row.created_at) },
          { key: "actions", label: t.actions, sortable: false,
            render: (row) => (
              <span style={{ display: "flex", gap: 6 }}>
                <button type="button" disabled={action.busy}
                  onClick={() => {
                    setEditingNote(row);
                    setNoteForm({
                      body: row.body, phase_id: row.phase_id || "",
                      is_pinned: row.is_pinned,
                    });
                  }}>{t.edit}</button>
                <button type="button" disabled={action.busy}
                  onClick={() => setConfirmDelete(
                    { kind: "note", row })}>{t.delete}</button>
              </span>
            ) },
        ]} />
      <form onSubmit={submitNote} style={cardStyle}>
        <div style={formStyle}>
          <Field label={t.addNote}>
            <textarea rows={3} required value={noteForm.body}
              onChange={(e) => setNoteForm(
                { ...noteForm, body: e.target.value })} /></Field>
          <SelectField label={t.phase} value={noteForm.phase_id}
            onChange={(value) => setNoteForm(
              { ...noteForm, phase_id: value })}
            options={phases.map((phase) => ({
              value: phase.id, label: `${phase.code} — ${phase.name}`,
            }))} emptyLabel={t.choose} />
          <Field label={t.pinned}>
            <input type="checkbox" checked={noteForm.is_pinned}
              onChange={(e) => setNoteForm(
                { ...noteForm, is_pinned: e.target.checked })} /></Field>
          <button type="submit" disabled={action.busy}>
            {editingNote ? t.save : t.addNote}
          </button>
          {editingNote && (
            <button type="button" onClick={() => {
              setEditingNote(null);
              setNoteForm({ body: "", phase_id: "", is_pinned: false });
            }}>{t.cancel}</button>
          )}
        </div>
      </form>
      {confirmDelete && (
        <ConfirmDialog t={t} busy={action.busy} confirmLabel={t.delete}
          message={`${t.delete}: ${confirmDelete.row.title
            || confirmDelete.row.body || ""}`}
          onCancel={() => setConfirmDelete(null)}
          onConfirm={async () => {
            await action.run(() => (confirmDelete.kind === "document"
              ? deleteDocument(company.id, project.id, confirmDelete.row.id)
              : deleteNote(company.id, project.id, confirmDelete.row.id)));
            setConfirmDelete(null);
          }} />
      )}
    </div>
  );
}

// ------------------------------------------------------------ activity
export function ProjectActivity({ company, t, project }) {
  const state = useAsync(async () => {
    const [timeline, history] = await Promise.all([
      getProjectTimeline(company.id, project.id),
      getProjectHistory(company.id, project.id).catch(() => []),
    ]);
    return { timeline, history };
  }, [company.id, project.id]);
  const timeline = state.data?.timeline;
  return (
    <div style={{ display: "grid", gap: 12 }}>
      <Notices t={t} loading={state.loading} error={state.error} />
      {timeline && (
        <div style={formStyle}>
          <span>{t.status}: <StatusBadge t={t} value={timeline.status} /></span>
          <span>{t.completion}: {timeline.completion_percent}%</span>
          <Bar percent={timeline.completion_percent} />
        </div>
      )}
      <h3 style={{ margin: 0 }}>{t.upcomingMilestones}</h3>
      <SortableTable t={t} rows={timeline?.milestones || []}
        searchKeys={["name", "status"]}
        columns={[
          { key: "name", label: t.milestone },
          { key: "due_date", label: t.dueDate,
            render: (row) => fmtDate(row.due_date) },
          { key: "status", label: t.status,
            render: (row) => <StatusBadge t={t} value={row.status} /> },
          { key: "progress_percent", label: t.progress,
            render: (row) => `${row.progress_percent}%` },
          { key: "budget_amount", label: t.budgetAmount,
            render: (row) => fmtMoney(row.budget_amount, project.currency) },
        ]} />
      <h3 style={{ margin: 0 }}>{t.history}</h3>
      <SortableTable t={t} rows={state.data?.history || []}
        searchKeys={["summary", "event_type", "actor_role"]}
        columns={[
          { key: "created_at", label: t.date,
            render: (row) => fmtDateTime(row.created_at) },
          { key: "event_type", label: t.event },
          { key: "summary", label: t.summary },
          { key: "from_status", label: t.status,
            render: (row) => (row.from_status
              ? `${enumLabel(t, "st", row.from_status)} → `
                + enumLabel(t, "st", row.to_status)
              : "—") },
          { key: "actor_role", label: t.actor },
        ]} />
    </div>
  );
}
