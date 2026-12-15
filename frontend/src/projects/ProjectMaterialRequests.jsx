import React, { useState } from "react";
import {
  listMaterialRequests, createMaterialRequest, updateMaterialRequest,
  materialRequestAction, uploadMaterialAttachment,
  downloadMaterialAttachment, deleteMaterialAttachment,
  getMaterialRequestHistory, getMaterialTraceability,
  getPendingApprovals, listApprovalPolicies, createApprovalPolicy,
  updateApprovalPolicy, deactivateApprovalPolicy, listPhases,
  listProjects,
} from "../services/projects";
import {
  PRIORITIES, MATERIAL_REQUEST_STATUSES, MATERIAL_REQUEST_CREATE_ROLES,
  POLICY_READ_ROLES, POLICY_WRITE_ROLES, APPROVER_ROLES, hasRole,
  cleanPayload, fmtMoney, fmtQty, validateMaterialLines,
  materialLineTotal, materialRequestTotal, isMaterialRequestEditable,
  validatePolicyForm,
} from "./projectHelpers";
import { enumLabel } from "./projectLabels";
import {
  useAsync, useAction, Notices, StatusBadge, SortableTable,
  ConfirmDialog, SelectField, Field, cardStyle, formStyle,
  fmtDate, fmtDateTime, memberOptions, namedOptions, saveBlob, optional,
} from "./shared";
import { KeyValues } from "../OperationsShared";

const emptyLine = () => ({
  item_description: "", specification: "", category: "",
  item_code: "", catalog_item_id: "", quantity: "1", unit: "",
  estimated_unit_price: "0", project_phase_id: "",
  preferred_supplier_id: "", notes: "",
});
const emptyRequest = () => ({
  description: "", department: "", engineer_membership_id: "",
  project_phase_id: "", priority: "normal", required_date: "",
  delivery_location: "", justification: "", preferred_supplier_id: "",
  currency: "", items: [emptyLine()],
});

function linePayload(line) {
  return cleanPayload({
    ...line,
    quantity: Number(line.quantity),
    estimated_unit_price: Number(line.estimated_unit_price || 0),
  });
}

export function TraceabilityView({ t, data }) {
  if (!data) return null;
  const money = (value) => (data.amounts_visible
    ? fmtMoney(value) : "—");
  const sections = [
    [t.rfqs, data.rfqs, (row) => row.rfq_number],
    [t.quotations, data.quotations,
      (row) => `${row.quotation_number || row.id.slice(0, 8)}`
        + ` — ${money(row.total_amount)} ${row.currency || ""}`],
    [t.awards, data.awards,
      (row) => `${row.id.slice(0, 8)} — ${money(row.awarded_amount)}`
        + ` ${row.currency || ""}`],
    [t.purchaseOrders, data.purchase_orders,
      (row) => `${row.po_number} (${row.kind}) — `
        + `${money(row.total_amount)} ${row.currency || ""}`],
    [t.goodsReceipts, data.goods_receipts,
      (row) => `${row.receipt_number} (${row.kind})`],
    [t.supplierInvoices, data.supplier_invoices,
      (row) => `${row.invoice_number} — ${money(row.total_amount)}`
        + ` ${row.currency || ""}`],
    [t.payments, data.payments,
      (row) => `${fmtDate(row.payment_date)} — ${money(row.amount)}`
        + ` ${row.currency || ""}`],
    [t.journalEntries, data.journal_entries,
      (row) => `${row.entry_number || row.id.slice(0, 8)}`
        + ` (${row.reference_type || ""})`],
  ];
  return (
    <div style={{ display: "grid", gap: 8 }}>
      {!data.amounts_visible && <p style={{ margin: 0 }}>
        {t.financialsRestricted}</p>}
      {sections.map(([label, rows, render]) => (
        <div key={label}>
          <strong>{label}</strong>
          {(rows || []).length === 0 ? <span> — {t.empty}</span> : (
            <ul style={{ margin: "4px 0" }}>
              {rows.map((row) => (
                <li key={row.id}>
                  {render(row)} · <StatusBadge t={t} value={row.status} />
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </div>
  );
}

export function MaterialRequestDetail({
  company, t, userRole, project, request, suppliers, phases,
  onChanged, onEdit,
}) {
  const [decision, setDecision] = useState(null);
  const [trace, setTrace] = useState(null);
  const [history, setHistory] = useState(null);
  const [attachmentTitle, setAttachmentTitle] = useState("");
  const [attachmentFile, setAttachmentFile] = useState(null);
  const action = useAction(t, onChanged);
  const editable = isMaterialRequestEditable(request.status);
  const currency = request.currency || project.currency;

  async function decide(kind, reason) {
    const payload = cleanPayload(
      kind === "approve" ? { comment: reason } : { reason });
    await action.run(() => materialRequestAction(
      company.id, project.id, request.id, kind, payload));
    setDecision(null);
  }

  return (
    <div style={{ ...cardStyle }}>
      <h3 style={{ margin: 0 }}>
        {request.request_number} · <StatusBadge t={t} value={request.status} />
        {request.transferred_at && <> · {t.transferred}</>}
      </h3>
      <Notices t={t} error={action.error} success={action.success} />
      <KeyValues entries={[
        [t.description, request.description],
        [t.justification, request.justification],
        [t.department, request.department],
        [t.priority, enumLabel(t, "pri", request.priority)],
        [t.requiredDate, fmtDate(request.required_date)],
        [t.deliveryLocation, request.delivery_location],
        [t.phase, request.phase
          ? `${request.phase.code} — ${request.phase.name}` : null],
        [t.preferredSupplier, request.preferred_supplier_name],
        [t.total, fmtMoney(request.estimated_total, currency)],
        [t.approvedBudget, request.budget
          ? fmtMoney(request.budget.approved_budget,
            request.budget.currency) : null],
        [t.overBudget, request.budget?.over_budget ? t.yes : t.no],
        [t.round, request.approval_round],
        [t.level, request.current_approval_level],
      ]} />
      <SortableTable t={t} rows={request.items || []}
        searchKeys={["item_description", "item_code", "category"]}
        columns={[
          { key: "item_description", label: t.itemDescription },
          { key: "specification", label: t.specification },
          { key: "category", label: t.category },
          { key: "item_code", label: t.itemCode },
          { key: "quantity", label: t.quantity,
            render: (row) => `${fmtQty(row.quantity)} ${row.unit}` },
          { key: "estimated_unit_price", label: t.estimatedUnitPrice,
            render: (row) => fmtMoney(row.estimated_unit_price, currency) },
          { key: "estimated_total", label: t.lineTotal,
            render: (row) => fmtMoney(row.estimated_total, currency) },
          { key: "project_phase_id", label: t.phase, sortable: false,
            render: (row) => phases.find(
              (phase) => phase.id === row.project_phase_id)?.name || "—" },
          { key: "preferred_supplier_id", label: t.preferredSupplier,
            sortable: false,
            render: (row) => suppliers.find(
              (supplier) => supplier.id === row.preferred_supplier_id)
              ?.name || "—" },
        ]} />

      <h4 style={{ margin: 0 }}>{t.approvalSteps}</h4>
      <SortableTable t={t} rows={request.approval_steps || []}
        searchKeys={["label", "status"]}
        columns={[
          { key: "round", label: t.round },
          { key: "level", label: t.level },
          { key: "label", label: t.approver },
          { key: "approver_role", label: t.approverRole },
          { key: "status", label: t.status,
            render: (row) => <StatusBadge t={t} value={row.status} /> },
          { key: "comment", label: t.comment },
          { key: "decided_at", label: t.date,
            render: (row) => fmtDateTime(row.decided_at) },
        ]} />

      <h4 style={{ margin: 0 }}>{t.attachments}</h4>
      <ul style={{ margin: 0 }}>
        {(request.attachments || []).map((attachment) => (
          <li key={attachment.id}>
            {attachment.title || attachment.original_filename}
            {" "}({attachment.file_size} B)
            <button type="button" disabled={action.busy}
              onClick={() => action.run(async () => {
                const blob = await downloadMaterialAttachment(
                  company.id, project.id, request.id, attachment.id);
                saveBlob(blob, attachment.original_filename);
              })}>{t.download}</button>
            {editable && (
              <button type="button" disabled={action.busy}
                onClick={() => action.run(() => deleteMaterialAttachment(
                  company.id, project.id, request.id, attachment.id))}>
                {t.delete}
              </button>
            )}
          </li>
        ))}
      </ul>
      {editable && (
        <div style={formStyle}>
          <Field label={t.titleField}>
            <input value={attachmentTitle}
              onChange={(e) => setAttachmentTitle(e.target.value)} />
          </Field>
          <Field label={t.file}>
            <input type="file"
              onChange={(e) => setAttachmentFile(e.target.files?.[0])} />
          </Field>
          <button type="button" disabled={action.busy}
            onClick={() => {
              if (!attachmentFile) {
                action.setError(t.errFile); return;
              }
              action.run(() => uploadMaterialAttachment(
                company.id, project.id, request.id,
                attachmentTitle, attachmentFile));
            }}>{t.upload}</button>
        </div>
      )}

      <div style={formStyle}>
        {editable && onEdit && (
          <button type="button" disabled={action.busy}
            onClick={() => onEdit(request)}>{t.edit}</button>
        )}
        {editable && (
          <button type="button" disabled={action.busy}
            onClick={() => action.run(() => materialRequestAction(
              company.id, project.id, request.id, "submit"))}>
            {t.submit}
          </button>
        )}
        {request.status === "pending_approval" && (
          <>
            <button type="button" disabled={action.busy}
              onClick={() => setDecision("approve")}>{t.approve}</button>
            <button type="button" disabled={action.busy}
              onClick={() => setDecision("reject")}>{t.reject}</button>
            <button type="button" disabled={action.busy}
              onClick={() => setDecision("request-revision")}>
              {t.requestRevision}
            </button>
          </>
        )}
        {request.status === "approved" && !request.transferred_at && (
          <button type="button" disabled={action.busy}
            onClick={() => action.run(() => materialRequestAction(
              company.id, project.id, request.id, "transfer"))}>
            {t.transferToProcurement}
          </button>
        )}
        {!["approved", "cancelled"].includes(request.status) && (
          <button type="button" disabled={action.busy}
            onClick={() => setDecision("cancel")}>{t.cancelRequest}</button>
        )}
        <button type="button" disabled={action.busy}
          onClick={() => action.run(async () => {
            setTrace(await getMaterialTraceability(
              company.id, project.id, request.id));
          })}>{t.traceability}</button>
        <button type="button" disabled={action.busy}
          onClick={() => action.run(async () => {
            setHistory(await getMaterialRequestHistory(
              company.id, project.id, request.id));
          })}>{t.history}</button>
      </div>
      {trace && <TraceabilityView t={t} data={trace} />}
      {history && (
        <SortableTable t={t} rows={history} searchKeys={["summary"]}
          columns={[
            { key: "created_at", label: t.date,
              render: (row) => fmtDateTime(row.created_at) },
            { key: "event_type", label: t.event },
            { key: "summary", label: t.summary },
            { key: "reason", label: t.reason },
            { key: "actor_role", label: t.actor },
          ]} />
      )}
      {decision && (
        <ConfirmDialog t={t} busy={action.busy}
          title={decision === "approve" ? t.approve
            : decision === "reject" ? t.reject
              : decision === "cancel" ? t.cancelRequest
                : t.requestRevision}
          confirmLabel={t.confirm}
          reasonLabel={decision === "approve" ? t.comment : t.reason}
          reasonRequired={decision !== "approve"}
          onCancel={() => setDecision(null)}
          onConfirm={(reason) => decide(decision, reason)} />
      )}
    </div>
  );
}

export function ProjectMaterialRequests({
  company, t, userRole, project, members, membersAvailable, suppliers,
}) {
  const canCreate = hasRole(MATERIAL_REQUEST_CREATE_ROLES, userRole);
  const [statusFilter, setStatusFilter] = useState("");
  const state = useAsync(async () => {
    const [requests, phases] = await Promise.all([
      listMaterialRequests(company.id, project.id,
        statusFilter ? { status: statusFilter } : {}),
      listPhases(company.id, project.id).catch(() => []),
    ]);
    return { requests, phases };
  }, [company.id, project.id, statusFilter]);
  const action = useAction(t, state.refresh);
  const [form, setForm] = useState(null);
  const [editing, setEditing] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const requests = state.data?.requests || [];
  const phases = state.data?.phases || [];
  const selected = requests.find((row) => row.id === selectedId);
  const phaseOptions = phases.map((phase) => ({
    value: phase.id, label: `${phase.code} — ${phase.name}`,
  }));
  const supplierOptions = namedOptions(suppliers, (row) => row.name);

  function startEdit(request) {
    setEditing(request);
    setForm({
      description: request.description || "",
      department: request.department || "",
      engineer_membership_id: request.engineer_membership_id || "",
      project_phase_id: request.project_phase_id || "",
      priority: request.priority || "normal",
      required_date: request.required_date
        ? String(request.required_date).slice(0, 10) : "",
      delivery_location: request.delivery_location || "",
      justification: request.justification || "",
      preferred_supplier_id: request.preferred_supplier_id || "",
      currency: request.currency || "",
      items: (request.items || []).map((item) => ({
        ...emptyLine(), ...item,
        project_phase_id: item.project_phase_id || "",
        preferred_supplier_id: item.preferred_supplier_id || "",
      })),
    });
  }

  async function submit(event, submitForApproval) {
    event.preventDefault();
    const errors = validateMaterialLines(form.items);
    if (errors.length) {
      action.setError(errors.map((key) => t[key]).join(" | ")); return;
    }
    const payload = cleanPayload({
      ...form,
      required_date: form.required_date
        ? `${form.required_date}T00:00:00` : "",
      items: form.items.map(linePayload),
      ...(editing ? {} : { submit: submitForApproval }),
    });
    const result = await action.run(async () => {
      if (editing) {
        const updated = await updateMaterialRequest(
          company.id, project.id, editing.id, payload);
        if (submitForApproval) {
          return materialRequestAction(
            company.id, project.id, editing.id, "submit");
        }
        return updated;
      }
      return createMaterialRequest(company.id, project.id, payload);
    });
    if (result) { setForm(null); setEditing(null); }
  }

  const setLine = (index, patch) => {
    const items = [...form.items];
    items[index] = { ...items[index], ...patch };
    setForm({ ...form, items });
  };

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <Notices t={t} loading={state.loading}
        error={state.error || action.error} success={action.success} />
      <div style={formStyle}>
        <SelectField label={t.status} value={statusFilter}
          onChange={setStatusFilter} emptyLabel={t.all}
          options={MATERIAL_REQUEST_STATUSES.map((status) => ({
            value: status, label: enumLabel(t, "st", status),
          }))} />
        {canCreate && !form && (
          <button type="button"
            onClick={() => { setEditing(null); setForm(emptyRequest()); }}>
            {t.newRequest}
          </button>
        )}
        <button type="button" onClick={state.refresh}>{t.refresh}</button>
      </div>
      <SortableTable t={t} rows={requests}
        searchKeys={["request_number", "description", "department",
          "status"]}
        columns={[
          { key: "request_number", label: t.requestNumber },
          { key: "status", label: t.status,
            render: (row) => <StatusBadge t={t} value={row.status} /> },
          { key: "priority", label: t.priority,
            render: (row) => enumLabel(t, "pri", row.priority) },
          { key: "phase", label: t.phase, sortable: false,
            render: (row) => row.phase?.name || "—" },
          { key: "required_date", label: t.requiredDate,
            render: (row) => fmtDate(row.required_date) },
          { key: "estimated_total", label: t.total,
            render: (row) => fmtMoney(row.estimated_total, row.currency) },
          { key: "items", label: t.lines, sortable: false,
            render: (row) => (row.items || []).length },
          { key: "transferred_at", label: t.transferred,
            render: (row) => (row.transferred_at ? t.yes : t.no) },
          { key: "actions", label: t.actions, sortable: false,
            render: (row) => (
              <button type="button"
                onClick={() => setSelectedId(
                  selectedId === row.id ? null : row.id)}>
                {t.details}
              </button>
            ) },
        ]} />
      {selected && (
        <MaterialRequestDetail company={company} t={t} userRole={userRole}
          project={project} request={selected} suppliers={suppliers}
          phases={phases} onChanged={state.refresh}
          onEdit={canCreate ? startEdit : null} />
      )}

      {form && (
        <form style={cardStyle}
          onSubmit={(event) => submit(event, false)}>
          <h3 style={{ margin: 0 }}>
            {editing ? editing.request_number : t.newRequest}
          </h3>
          <div style={formStyle}>
            <Field label={t.description}>
              <input value={form.description}
                onChange={(e) => setForm(
                  { ...form, description: e.target.value })} /></Field>
            <Field label={t.department}>
              <input value={form.department}
                onChange={(e) => setForm(
                  { ...form, department: e.target.value })} /></Field>
            {membersAvailable ? (
              <SelectField label={t.engineer}
                value={form.engineer_membership_id}
                onChange={(value) => setForm(
                  { ...form, engineer_membership_id: value })}
                options={memberOptions(members)} emptyLabel={t.choose} />
            ) : (
              <Field label={`${t.engineer} (${t.memberIdManual})`}>
                <input value={form.engineer_membership_id}
                  onChange={(e) => setForm(
                    { ...form, engineer_membership_id: e.target.value })} />
              </Field>
            )}
            <SelectField label={t.phase} value={form.project_phase_id}
              onChange={(value) => setForm(
                { ...form, project_phase_id: value })}
              options={phaseOptions} emptyLabel={t.choose} />
            <SelectField label={t.priority} includeEmpty={false}
              value={form.priority}
              onChange={(value) => setForm({ ...form, priority: value })}
              options={PRIORITIES.map((priority) => ({
                value: priority, label: enumLabel(t, "pri", priority),
              }))} />
            <Field label={t.requiredDate}>
              <input type="date" value={form.required_date}
                onChange={(e) => setForm(
                  { ...form, required_date: e.target.value })} /></Field>
            <Field label={t.deliveryLocation}>
              <input value={form.delivery_location}
                onChange={(e) => setForm(
                  { ...form, delivery_location: e.target.value })} /></Field>
            <Field label={t.justification}>
              <input value={form.justification}
                onChange={(e) => setForm(
                  { ...form, justification: e.target.value })} /></Field>
            <SelectField label={t.preferredSupplier}
              value={form.preferred_supplier_id}
              onChange={(value) => setForm(
                { ...form, preferred_supplier_id: value })}
              options={supplierOptions} emptyLabel={t.choose} />
            <Field label={t.currency}>
              <input maxLength={3} value={form.currency}
                placeholder={project.currency}
                onChange={(e) => setForm(
                  { ...form, currency: e.target.value.toUpperCase() })} />
            </Field>
          </div>
          <h4 style={{ margin: 0 }}>{t.lines}</h4>
          {form.items.map((line, index) => (
            <div key={index} style={{ ...cardStyle, padding: 8 }}>
              <div style={formStyle}>
                <Field label={t.itemDescription}>
                  <input required value={line.item_description}
                    onChange={(e) => setLine(index,
                      { item_description: e.target.value })} /></Field>
                <Field label={t.specification}>
                  <input value={line.specification || ""}
                    onChange={(e) => setLine(index,
                      { specification: e.target.value })} /></Field>
                <Field label={t.category}>
                  <input value={line.category || ""}
                    onChange={(e) => setLine(index,
                      { category: e.target.value })} /></Field>
                <Field label={t.itemCode}>
                  <input value={line.item_code || ""}
                    onChange={(e) => setLine(index,
                      { item_code: e.target.value })} /></Field>
                <Field label={t.quantity}>
                  <input type="number" min="0" step="any" required
                    value={line.quantity}
                    onChange={(e) => setLine(index,
                      { quantity: e.target.value })} /></Field>
                <Field label={t.unit}>
                  <input required value={line.unit}
                    onChange={(e) => setLine(index,
                      { unit: e.target.value })} /></Field>
                <Field label={t.estimatedUnitPrice}>
                  <input type="number" min="0" step="any"
                    value={line.estimated_unit_price}
                    onChange={(e) => setLine(index,
                      { estimated_unit_price: e.target.value })} /></Field>
                <span>{t.lineTotal}: {fmtMoney(materialLineTotal(line),
                  form.currency || project.currency)}</span>
                <SelectField label={t.phase} value={line.project_phase_id}
                  onChange={(value) => setLine(index,
                    { project_phase_id: value })}
                  options={phaseOptions} emptyLabel={t.choose} />
                <SelectField label={t.preferredSupplier}
                  value={line.preferred_supplier_id}
                  onChange={(value) => setLine(index,
                    { preferred_supplier_id: value })}
                  options={supplierOptions} emptyLabel={t.choose} />
                <Field label={t.notes}>
                  <input value={line.notes || ""}
                    onChange={(e) => setLine(index,
                      { notes: e.target.value })} /></Field>
                <button type="button" disabled={form.items.length <= 1}
                  onClick={() => setForm({
                    ...form,
                    items: form.items.filter((_, i) => i !== index),
                  })}>{t.removeLine}</button>
              </div>
            </div>
          ))}
          <div style={formStyle}>
            <button type="button" onClick={() => setForm({
              ...form, items: [...form.items, emptyLine()],
            })}>{t.addLine}</button>
            <strong>{t.total}: {fmtMoney(
              materialRequestTotal(form.items),
              form.currency || project.currency)}</strong>
            <button type="submit" disabled={action.busy}>
              {t.saveDraft}
            </button>
            <button type="button" disabled={action.busy}
              onClick={(event) => submit(event, true)}>
              {t.saveAndSubmit}
            </button>
            <button type="button" onClick={() => {
              setForm(null); setEditing(null);
            }}>{t.cancel}</button>
          </div>
        </form>
      )}
    </div>
  );
}

// ---------------------------------------------------------- inbox
export function ApprovalInbox({ company, t, userRole, suppliers,
  onOpenProject }) {
  const state = useAsync(
    () => getPendingApprovals(company.id), [company.id]);
  const rows = (state.data || []).filter((entry) => entry.request);
  return (
    <div style={{ display: "grid", gap: 12 }}>
      <Notices t={t} loading={state.loading} error={state.error} />
      <h3 style={{ margin: 0 }}>{t.pendingForYou} ({rows.length})</h3>
      {rows.length === 0 && !state.loading && <p>{t.noPending}</p>}
      {rows.map((entry) => (
        <div key={entry.step.id} style={{ display: "grid", gap: 8 }}>
          <div style={formStyle}>
            <strong>{entry.request.project_code} — {
              entry.request.project_name}</strong>
            <span>{t.level} {entry.step.level}: {entry.step.label}</span>
            {onOpenProject && (
              <button type="button" onClick={() => onOpenProject(
                entry.request.project_id)}>{t.details}</button>
            )}
          </div>
          <MaterialRequestDetail company={company} t={t}
            userRole={userRole}
            project={{ id: entry.request.project_id,
              currency: entry.request.currency }}
            request={entry.request} suppliers={suppliers} phases={[]}
            onChanged={state.refresh} onEdit={null} />
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------- policies
const emptyPolicy = () => ({
  name: "", project_id: "", department: "", currency: "",
  min_amount: "0", max_amount: "", allow_over_budget: false,
  priority: "0", is_active: true,
  levels: [{ label: "", approver_role: "general_manager",
    approver_membership_id: "" }],
});

export function ApprovalPolicies({ company, t, userRole, members,
  membersAvailable }) {
  const canRead = hasRole(POLICY_READ_ROLES, userRole);
  const canWrite = hasRole(POLICY_WRITE_ROLES, userRole);
  const state = useAsync(async () => {
    if (!canRead) return { policies: [], projects: [] };
    const [policies, projects] = await Promise.all([
      listApprovalPolicies(company.id),
      optional(() => listProjects(company.id)),
    ]);
    return { policies, projects: projects.rows };
  }, [company.id, canRead]);
  const action = useAction(t, state.refresh);
  const [form, setForm] = useState(null);
  const [editing, setEditing] = useState(null);
  const [confirmOff, setConfirmOff] = useState(null);
  if (!canRead) return <p>{t.financialsRestricted}</p>;
  const policies = state.data?.policies || [];
  const projects = state.data?.projects || [];

  async function submit(event) {
    event.preventDefault();
    const errors = validatePolicyForm(form);
    if (errors.length) {
      action.setError(errors.map((key) => t[key]).join(" | ")); return;
    }
    // Nullable fields are sent as explicit null when cleared so an
    // edit can remove a previously set cap/project/department/
    // currency (cleanPayload would strip them and keep the old
    // server value). Omitted fields keep their value server-side.
    const payload = {
      name: form.name.trim(),
      project_id: form.project_id || null,
      department: form.department.trim() || null,
      currency: form.currency.trim() || null,
      max_amount: form.max_amount === "" || form.max_amount === null
        ? null : Number(form.max_amount),
      min_amount: Number(form.min_amount || 0),
      allow_over_budget: form.allow_over_budget,
      priority: Number(form.priority || 0),
      is_active: form.is_active,
      levels: form.levels.map((level) => cleanPayload(level)),
    };
    const result = await action.run(() => (editing
      ? updateApprovalPolicy(company.id, editing.id, payload)
      : createApprovalPolicy(company.id, payload)));
    if (result) { setForm(null); setEditing(null); }
  }

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <Notices t={t} loading={state.loading}
        error={state.error || action.error} success={action.success} />
      <SortableTable t={t} rows={policies}
        searchKeys={["name", "department", "currency"]}
        columns={[
          { key: "name", label: t.policyName },
          { key: "project_id", label: t.project, sortable: false,
            render: (row) => projects.find(
              (project) => project.id === row.project_id)
              ?.project_code || (row.project_id ? row.project_id.slice(0, 8)
                : t.all) },
          { key: "department", label: t.department },
          { key: "currency", label: t.currency },
          { key: "min_amount", label: t.minAmount,
            render: (row) => fmtMoney(row.min_amount, row.currency) },
          { key: "max_amount", label: t.maxAmount,
            render: (row) => fmtMoney(row.max_amount, row.currency) },
          { key: "levels", label: t.approvalLevels, sortable: false,
            render: (row) => (row.levels || []).map((level) =>
              level.label || level.approver_role
              || level.approver_membership_id).join(" → ") || "—" },
          { key: "allow_over_budget", label: t.allowOverBudget,
            render: (row) => (row.allow_over_budget ? t.yes : t.no) },
          { key: "priority", label: t.policyPriority },
          { key: "is_active", label: t.status,
            render: (row) => (row.is_active ? t.active : t.inactive) },
          ...(canWrite ? [{
            key: "actions", label: t.actions, sortable: false,
            render: (row) => (
              <span style={{ display: "flex", gap: 6 }}>
                <button type="button" disabled={action.busy}
                  onClick={() => {
                    setEditing(row);
                    setForm({
                      name: row.name, project_id: row.project_id || "",
                      department: row.department || "",
                      currency: row.currency || "",
                      min_amount: row.min_amount,
                      max_amount: row.max_amount ?? "",
                      allow_over_budget: row.allow_over_budget,
                      priority: row.priority, is_active: row.is_active,
                      levels: (row.levels || []).map((level) => ({
                        label: level.label || "",
                        approver_role: level.approver_role || "",
                        approver_membership_id:
                          level.approver_membership_id || "",
                      })),
                    });
                  }}>{t.edit}</button>
                {row.is_active && (
                  <button type="button" disabled={action.busy}
                    onClick={() => setConfirmOff(row)}>
                    {t.deactivate}
                  </button>
                )}
              </span>
            ),
          }] : []),
        ]} />
      {canWrite && !form && (
        <button type="button" onClick={() => {
          setEditing(null); setForm(emptyPolicy());
        }}>{t.create}</button>
      )}
      {form && (
        <form onSubmit={submit} style={cardStyle}>
          <div style={formStyle}>
            <Field label={t.policyName}>
              <input required value={form.name}
                onChange={(e) => setForm(
                  { ...form, name: e.target.value })} /></Field>
            <SelectField label={t.project} value={form.project_id}
              onChange={(value) => setForm({ ...form, project_id: value })}
              options={projects.map((project) => ({
                value: project.id,
                label: `${project.project_code} — ${project.name}`,
              }))} emptyLabel={t.all} />
            <Field label={t.department}>
              <input value={form.department}
                onChange={(e) => setForm(
                  { ...form, department: e.target.value })} /></Field>
            <Field label={t.currency}>
              <input maxLength={3} value={form.currency}
                onChange={(e) => setForm(
                  { ...form, currency: e.target.value.toUpperCase() })} />
            </Field>
            <Field label={t.minAmount}>
              <input type="number" min="0" step="any" required
                value={form.min_amount}
                onChange={(e) => setForm(
                  { ...form, min_amount: e.target.value })} /></Field>
            <Field label={t.maxAmount}>
              <input type="number" min="0" step="any"
                value={form.max_amount}
                onChange={(e) => setForm(
                  { ...form, max_amount: e.target.value })} /></Field>
            <Field label={t.policyPriority}>
              <input type="number" value={form.priority}
                onChange={(e) => setForm(
                  { ...form, priority: e.target.value })} /></Field>
            <Field label={t.allowOverBudget}>
              <input type="checkbox" checked={form.allow_over_budget}
                onChange={(e) => setForm(
                  { ...form, allow_over_budget: e.target.checked })} />
            </Field>
            <Field label={t.active}>
              <input type="checkbox" checked={form.is_active}
                onChange={(e) => setForm(
                  { ...form, is_active: e.target.checked })} />
            </Field>
          </div>
          <h4 style={{ margin: 0 }}>{t.approvalLevels}</h4>
          {form.levels.map((level, index) => (
            <div key={index} style={formStyle}>
              <Field label={t.titleField}>
                <input value={level.label}
                  onChange={(e) => {
                    const levels = [...form.levels];
                    levels[index] = { ...level, label: e.target.value };
                    setForm({ ...form, levels });
                  }} /></Field>
              <SelectField label={t.approverRole}
                value={level.approver_role}
                onChange={(value) => {
                  const levels = [...form.levels];
                  levels[index] = {
                    ...level, approver_role: value,
                    approver_membership_id: value
                      ? "" : level.approver_membership_id,
                  };
                  setForm({ ...form, levels });
                }}
                options={APPROVER_ROLES.map((role) => ({
                  value: role, label: role,
                }))} emptyLabel={t.choose} />
              {membersAvailable ? (
                <SelectField label={t.approverMember}
                  value={level.approver_membership_id}
                  onChange={(value) => {
                    const levels = [...form.levels];
                    levels[index] = {
                      ...level, approver_membership_id: value,
                      approver_role: value ? "" : level.approver_role,
                    };
                    setForm({ ...form, levels });
                  }}
                  options={memberOptions(members)} emptyLabel={t.choose} />
              ) : (
                <Field label={t.approverMember}>
                  <input value={level.approver_membership_id}
                    onChange={(e) => {
                      const levels = [...form.levels];
                      levels[index] = {
                        ...level,
                        approver_membership_id: e.target.value,
                        approver_role: e.target.value
                          ? "" : level.approver_role,
                      };
                      setForm({ ...form, levels });
                    }} /></Field>
              )}
              <button type="button" onClick={() => setForm({
                ...form,
                levels: form.levels.filter((_, i) => i !== index),
              })}>{t.removeLine}</button>
            </div>
          ))}
          <div style={formStyle}>
            <button type="button" onClick={() => setForm({
              ...form,
              levels: [...form.levels, { label: "", approver_role: "",
                approver_membership_id: "" }],
            })}>{t.addLine}</button>
            <button type="submit" disabled={action.busy}>{t.save}</button>
            <button type="button" onClick={() => {
              setForm(null); setEditing(null);
            }}>{t.cancel}</button>
          </div>
        </form>
      )}
      {confirmOff && (
        <ConfirmDialog t={t} busy={action.busy}
          confirmLabel={t.deactivate}
          message={`${t.deactivate}: ${confirmOff.name}`}
          onCancel={() => setConfirmOff(null)}
          onConfirm={async () => {
            await action.run(() => deactivateApprovalPolicy(
              company.id, confirmOff.id));
            setConfirmOff(null);
          }} />
      )}
    </div>
  );
}
