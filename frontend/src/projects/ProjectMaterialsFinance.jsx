import React, { useState } from "react";
import {
  getProjectMaterials, reserveMaterial, releaseReservation,
  issueMaterial, returnMaterial, transferMaterial, listPhases,
  listProjects, listExpenses, createExpense, expenseAction,
  listLaborEntries, createLaborEntry, laborAction, listDocuments,
} from "../services/projects";
import {
  getWarehouses, getInventoryItems, getInventoryBins,
} from "../services/inventory";
import { getLedgerPeriods, getLedgerAccounts } from "../services/api";
import {
  COST_CATEGORIES, EXPENSE_STATUSES, MATERIAL_WRITE_ROLES,
  EXPENSE_CREATE_ROLES, EXPENSE_APPROVER_ROLES, EXPENSE_VOID_ROLES,
  EXPENSE_PAYMENT_ROLES, hasRole, cleanPayload, fmtMoney, fmtQty,
  validateExpenseForm, validateLaborForm,
} from "./projectHelpers";
import { enumLabel } from "./projectLabels";
import {
  useAsync, useAction, Notices, StatusBadge, SortableTable,
  ConfirmDialog, SelectField, Field, cardStyle, formStyle,
  fmtDate, fmtDateTime, memberOptions, namedOptions, optional, shortId,
} from "./shared";

// ------------------------------------------------------------ materials
export function ProjectMaterials({ company, t, userRole, project }) {
  const canWrite = hasRole(MATERIAL_WRITE_ROLES, userRole);
  const [filters, setFilters] = useState(
    { phase_id: "", date_from: "", date_to: "" });
  const state = useAsync(async () => {
    const [materials, phases, warehouses, items, projects] =
      await Promise.all([
        getProjectMaterials(company.id, project.id, cleanPayload(filters)),
        listPhases(company.id, project.id).catch(() => []),
        optional(() => getWarehouses(company.id)),
        optional(() => getInventoryItems(company.id)),
        optional(() => listProjects(company.id)),
      ]);
    return {
      materials, phases, warehouses: warehouses.rows,
      items: items.rows, projects: projects.rows,
      pickersAvailable: warehouses.available && items.available,
    };
  }, [company.id, project.id, filters.phase_id, filters.date_from,
    filters.date_to]);
  const action = useAction(t, state.refresh);
  const [mode, setMode] = useState("reserve");
  const [form, setForm] = useState({
    warehouse_id: "", bin_id: "", item_id: "", quantity: "1",
    phase_id: "", counts_toward_actual: true, reservation_id: "",
    issue_movement_id: "", destination_project_id: "",
    destination_phase_id: "", notes: "",
  });
  const [bins, setBins] = useState([]);
  const [confirmRelease, setConfirmRelease] = useState(null);
  const materials = state.data?.materials || {};
  const phases = state.data?.phases || [];
  const warehouses = state.data?.warehouses || [];
  const items = state.data?.items || [];
  const projects = (state.data?.projects || [])
    .filter((row) => row.id !== project.id);
  const financial = !materials.financials_restricted;

  async function loadBins(warehouseId) {
    setForm((prev) => ({ ...prev, warehouse_id: warehouseId, bin_id: "" }));
    if (!warehouseId) { setBins([]); return; }
    const result = await optional(
      () => getInventoryBins(company.id, warehouseId));
    setBins(result.rows);
  }

  async function submit(event) {
    event.preventDefault();
    if (!form.warehouse_id || !(Number(form.quantity) > 0)
      || (mode !== "return" && !form.item_id)
      || (mode === "return" && !form.issue_movement_id)
      || (mode === "transfer" && !form.destination_project_id)) {
      action.setError(t.errRequired); return;
    }
    const base = cleanPayload({
      warehouse_id: form.warehouse_id, bin_id: form.bin_id,
      quantity: Number(form.quantity), notes: form.notes,
    });
    const calls = {
      reserve: () => reserveMaterial(company.id, project.id, {
        ...base, item_id: form.item_id,
        ...cleanPayload({ phase_id: form.phase_id }),
        counts_toward_actual: form.counts_toward_actual,
      }),
      issue: () => issueMaterial(company.id, project.id, {
        ...base, item_id: form.item_id,
        ...cleanPayload({
          phase_id: form.phase_id,
          reservation_id: form.reservation_id,
        }),
        counts_toward_actual: form.counts_toward_actual,
      }),
      return: () => returnMaterial(company.id, project.id, {
        ...base, issue_movement_id: form.issue_movement_id,
      }),
      transfer: () => transferMaterial(company.id, project.id, {
        ...base, item_id: form.item_id,
        destination_project_id: form.destination_project_id,
        ...cleanPayload({
          phase_id: form.phase_id,
          destination_phase_id: form.destination_phase_id,
        }),
        counts_toward_actual: form.counts_toward_actual,
      }),
    };
    await action.run(calls[mode]);
  }

  const modeLabels = {
    reserve: t.reserve, issue: t.issue,
    return: t.returnMaterial, transfer: t.transfer,
  };

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <Notices t={t} loading={state.loading}
        error={state.error || action.error} success={action.success} />
      {!financial && <p style={{ margin: 0 }}>{t.financialsRestricted}</p>}
      <div style={formStyle}>
        <SelectField label={t.phase} value={filters.phase_id}
          onChange={(value) => setFilters({ ...filters, phase_id: value })}
          options={phases.map((phase) => ({
            value: phase.id, label: `${phase.code} — ${phase.name}`,
          }))} emptyLabel={t.all} />
        <Field label={t.dateFrom}>
          <input type="date" value={filters.date_from}
            onChange={(e) => setFilters(
              { ...filters, date_from: e.target.value })} /></Field>
        <Field label={t.dateTo}>
          <input type="date" value={filters.date_to}
            onChange={(e) => setFilters(
              { ...filters, date_to: e.target.value })} /></Field>
      </div>

      <h3 style={{ margin: 0 }}>{t.purchased}</h3>
      <SortableTable t={t} rows={materials.purchased || []}
        rowKey={(row) => row.item_key}
        searchKeys={["description"]}
        columns={[
          { key: "description", label: t.itemDescription },
          { key: "purchased_quantity", label: t.quantity,
            render: (row) => fmtQty(row.purchased_quantity) },
          ...(financial ? [{
            key: "purchased_value", label: t.total,
            render: (row) => fmtMoney(
              row.purchased_value, project.currency),
          }] : []),
        ]} />

      <h3 style={{ margin: 0 }}>{t.materials}</h3>
      <SortableTable t={t} rows={materials.items || []}
        rowKey={(row) => row.item_id}
        searchKeys={["item_name", "sku"]}
        columns={[
          { key: "item_name", label: t.item,
            render: (row) => row.item_name || shortId(row.item_id) },
          { key: "sku", label: t.itemCode },
          { key: "unit", label: t.unit },
          { key: "received_quantity", label: t.received,
            render: (row) => fmtQty(row.received_quantity) },
          { key: "reserved_quantity", label: t.reserved,
            render: (row) => fmtQty(row.reserved_quantity) },
          { key: "issued_quantity", label: t.issued,
            render: (row) => fmtQty(row.issued_quantity) },
          { key: "returned_quantity", label: t.returned,
            render: (row) => fmtQty(row.returned_quantity) },
          { key: "transferred_in_quantity", label: t.transferredIn,
            render: (row) => fmtQty(row.transferred_in_quantity) },
          { key: "transferred_out_quantity", label: t.transferredOut,
            render: (row) => fmtQty(row.transferred_out_quantity) },
          { key: "site_balance_quantity", label: t.siteBalance,
            render: (row) => fmtQty(row.site_balance_quantity) },
          ...(financial ? [{
            key: "consumed_value", label: t.consumedValue,
            render: (row) => fmtMoney(row.consumed_value, project.currency),
          }] : []),
        ]} />

      <h3 style={{ margin: 0 }}>{t.movements}</h3>
      <SortableTable t={t} rows={materials.movements || []}
        searchKeys={["movement_type", "notes"]}
        columns={[
          { key: "created_at", label: t.date,
            render: (row) => fmtDateTime(row.created_at) },
          { key: "movement_type", label: t.movementType,
            render: (row) => enumLabel(t, "st", row.movement_type) },
          { key: "item_id", label: t.item, sortable: false,
            render: (row) => items.find((item) => item.id === row.item_id)
              ?.name || shortId(row.item_id) },
          { key: "quantity", label: t.quantity,
            render: (row) => fmtQty(row.quantity) },
          ...(financial ? [
            { key: "unit_cost", label: t.unitCost,
              render: (row) => fmtMoney(row.unit_cost, project.currency) },
            { key: "total_value", label: t.total,
              render: (row) => fmtMoney(row.total_value, project.currency) },
          ] : []),
          { key: "counts_toward_actual", label: t.countsTowardActual,
            render: (row) => (row.counts_toward_actual ? t.yes : t.no) },
          { key: "notes", label: t.notes },
          ...(canWrite ? [{
            key: "actions", label: t.actions, sortable: false,
            render: (row) => (row.movement_type === "stock_reservation"
              ? (
                <button type="button" disabled={action.busy}
                  onClick={() => setConfirmRelease(row)}>{t.release}</button>
              ) : "—"),
          }] : []),
        ]} />

      {canWrite && (
        <form onSubmit={submit} style={cardStyle}>
          <div style={formStyle}>
            {Object.keys(modeLabels).map((key) => (
              <button key={key} type="button"
                aria-pressed={mode === key}
                style={{ fontWeight: mode === key ? 700 : 400 }}
                onClick={() => setMode(key)}>{modeLabels[key]}</button>
            ))}
          </div>
          {!state.data?.pickersAvailable && (
            <p style={{ margin: 0 }}>{t.pickerUnavailable}</p>
          )}
          <div style={formStyle}>
            {warehouses.length ? (
              <SelectField label={t.warehouse} required
                value={form.warehouse_id} onChange={loadBins}
                options={namedOptions(warehouses,
                  (row) => row.name || row.code || shortId(row.id))}
                emptyLabel={t.choose} />
            ) : (
              <Field label={`${t.warehouse} ID`}>
                <input required value={form.warehouse_id}
                  onChange={(e) => setForm(
                    { ...form, warehouse_id: e.target.value })} /></Field>
            )}
            {bins.length > 0 && (
              <SelectField label={t.bin} value={form.bin_id}
                onChange={(value) => setForm({ ...form, bin_id: value })}
                options={namedOptions(bins,
                  (row) => row.code || row.name || shortId(row.id))}
                emptyLabel={t.choose} />
            )}
            {mode !== "return" && (items.length ? (
              <SelectField label={t.item} required value={form.item_id}
                onChange={(value) => setForm({ ...form, item_id: value })}
                options={namedOptions(items, (row) =>
                  `${row.sku ? `${row.sku} — ` : ""}${row.name}`)}
                emptyLabel={t.choose} />
            ) : (
              <Field label={`${t.item} ID`}>
                <input required value={form.item_id}
                  onChange={(e) => setForm(
                    { ...form, item_id: e.target.value })} /></Field>
            ))}
            {mode === "return" && (
              <SelectField label={t.issueMovementId} required
                value={form.issue_movement_id}
                onChange={(value) => setForm(
                  { ...form, issue_movement_id: value })}
                options={(materials.movements || [])
                  .filter((row) => row.movement_type === "issue")
                  .map((row) => ({
                    value: row.id,
                    label: `${fmtDateTime(row.created_at)} · `
                      + `${fmtQty(row.quantity)} · ${shortId(row.id)}`,
                  }))} emptyLabel={t.choose} />
            )}
            {mode === "transfer" && (
              <SelectField label={t.destinationProject} required
                value={form.destination_project_id}
                onChange={(value) => setForm(
                  { ...form, destination_project_id: value })}
                options={projects.map((row) => ({
                  value: row.id,
                  label: `${row.project_code} — ${row.name}`,
                }))} emptyLabel={t.choose} />
            )}
            <Field label={t.quantity}>
              <input type="number" min="0" step="any" required
                value={form.quantity}
                onChange={(e) => setForm(
                  { ...form, quantity: e.target.value })} /></Field>
            <SelectField label={t.phase} value={form.phase_id}
              onChange={(value) => setForm({ ...form, phase_id: value })}
              options={phases.map((phase) => ({
                value: phase.id, label: `${phase.code} — ${phase.name}`,
              }))} emptyLabel={t.choose} />
            {mode === "issue" && (
              <Field label={t.reservationId}>
                <input value={form.reservation_id}
                  onChange={(e) => setForm(
                    { ...form, reservation_id: e.target.value })} /></Field>
            )}
            {mode !== "return" && (
              <Field label={t.countsTowardActual}>
                <input type="checkbox" checked={form.counts_toward_actual}
                  onChange={(e) => setForm(
                    { ...form, counts_toward_actual: e.target.checked })} />
              </Field>
            )}
            <Field label={t.notes}>
              <input value={form.notes}
                onChange={(e) => setForm(
                  { ...form, notes: e.target.value })} /></Field>
            <button type="submit" disabled={action.busy}>
              {modeLabels[mode]}
            </button>
          </div>
        </form>
      )}
      {confirmRelease && (
        <ConfirmDialog t={t} busy={action.busy} confirmLabel={t.release}
          message={`${t.release}: ${fmtQty(confirmRelease.quantity)}`}
          onCancel={() => setConfirmRelease(null)}
          onConfirm={async () => {
            await action.run(() => releaseReservation(
              company.id, project.id, confirmRelease.id));
            setConfirmRelease(null);
          }} />
      )}
    </div>
  );
}

// ------------------------------------------------------------ expenses
const emptyExpense = () => ({
  expense_number: "", category: "other", subcategory: "",
  department: "", phase_id: "", expense_date: "", description: "",
  currency: "", amount: "", tax_amount: "0",
  employee_membership_id: "", supplier_id: "", document_id: "",
  document_reference: "",
});

export function ProjectExpenses({ company, t, userRole, project,
  members, membersAvailable, suppliers }) {
  const canCreate = hasRole(EXPENSE_CREATE_ROLES, userRole);
  const canApprove = hasRole(EXPENSE_APPROVER_ROLES, userRole);
  const canVoid = hasRole(EXPENSE_VOID_ROLES, userRole);
  const canPay = hasRole(EXPENSE_PAYMENT_ROLES, userRole);
  const [statusFilter, setStatusFilter] = useState("");
  const state = useAsync(async () => {
    const [expenses, phases, documents, periods, accounts] =
      await Promise.all([
        listExpenses(company.id, project.id,
          statusFilter ? { status: statusFilter } : {}),
        listPhases(company.id, project.id).catch(() => []),
        optional(() => listDocuments(company.id, project.id)),
        optional(() => getLedgerPeriods(company.id)),
        optional(() => getLedgerAccounts(company.id)),
      ]);
    return {
      expenses, phases, documents: documents.rows,
      periods: periods.rows, accounts: accounts.rows,
    };
  }, [company.id, project.id, statusFilter]);
  const action = useAction(t, state.refresh);
  const [form, setForm] = useState(null);
  const [decision, setDecision] = useState(null);
  const expenses = state.data?.expenses || [];
  const phases = state.data?.phases || [];

  async function submit(event) {
    event.preventDefault();
    const errors = validateExpenseForm(form);
    if (errors.length) {
      action.setError(errors.map((key) => t[key]).join(" | ")); return;
    }
    const payload = cleanPayload({
      ...form, amount: Number(form.amount),
      tax_amount: Number(form.tax_amount || 0),
    });
    const result = await action.run(
      () => createExpense(company.id, project.id, payload));
    if (result) setForm(null);
  }

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <Notices t={t} loading={state.loading}
        error={state.error || action.error} success={action.success} />
      <div style={formStyle}>
        <SelectField label={t.status} value={statusFilter}
          onChange={setStatusFilter} emptyLabel={t.all}
          options={EXPENSE_STATUSES.map((status) => ({
            value: status, label: enumLabel(t, "st", status),
          }))} />
        {canCreate && !form && (
          <button type="button" onClick={() => setForm(emptyExpense())}>
            {t.newExpense}
          </button>
        )}
      </div>
      <SortableTable t={t} rows={expenses}
        searchKeys={["expense_number", "description", "category",
          "department", "status"]}
        columns={[
          { key: "expense_number", label: t.expenseNumber },
          { key: "expense_date", label: t.date,
            render: (row) => fmtDate(row.expense_date) },
          { key: "category", label: t.category,
            render: (row) => enumLabel(t, "cat", row.category) },
          { key: "description", label: t.description },
          { key: "phase_id", label: t.phase, sortable: false,
            render: (row) => phases.find(
              (phase) => phase.id === row.phase_id)?.name || "—" },
          { key: "total_amount", label: t.total,
            render: (row) => fmtMoney(row.total_amount, row.currency) },
          { key: "paid_amount", label: t.paid,
            render: (row) => fmtMoney(row.paid_amount, row.currency) },
          { key: "outstanding", label: t.outstanding,
            render: (row) => fmtMoney(row.outstanding, row.currency) },
          { key: "status", label: t.status,
            render: (row) => <StatusBadge t={t} value={row.status} /> },
          { key: "payment_status", label: t.paymentStatus,
            render: (row) => (
              <StatusBadge t={t} value={row.payment_status} />) },
          {
            key: "actions", label: t.actions, sortable: false,
            render: (row) => (
              <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {row.status === "draft" && canCreate && (
                  <button type="button" disabled={action.busy}
                    onClick={() => action.run(() => expenseAction(
                      company.id, project.id, row.id, "submit"))}>
                    {t.submit}
                  </button>
                )}
                {row.status === "submitted" && canApprove && (
                  <>
                    <button type="button" disabled={action.busy}
                      onClick={() => setDecision(
                        { row, kind: "approve" })}>{t.approve}</button>
                    <button type="button" disabled={action.busy}
                      onClick={() => setDecision(
                        { row, kind: "reject" })}>{t.reject}</button>
                  </>
                )}
                {row.status === "approved" && !row.journal_entry_id
                  && canPay && (
                  <button type="button" disabled={action.busy}
                    onClick={() => setDecision(
                      { row, kind: "prepare-journal" })}>
                    {t.prepareJournal}
                  </button>
                )}
                {row.status === "approved" && canPay
                  && Number(row.outstanding) > 0 && (
                  <button type="button" disabled={action.busy}
                    onClick={() => setDecision(
                      { row, kind: "record-payment" })}>
                    {t.recordPayment}
                  </button>
                )}
                {["draft", "submitted", "approved"].includes(row.status)
                  && canVoid && (
                  <button type="button" disabled={action.busy}
                    onClick={() => setDecision(
                      { row, kind: "void" })}>{t.void}</button>
                )}
              </span>
            ),
          },
        ]} />

      {form && (
        <form onSubmit={submit} style={cardStyle}>
          <div style={formStyle}>
            <Field label={t.expenseNumber}>
              <input required value={form.expense_number}
                onChange={(e) => setForm(
                  { ...form, expense_number: e.target.value })} /></Field>
            <SelectField label={t.category} includeEmpty={false}
              value={form.category}
              onChange={(value) => setForm({ ...form, category: value })}
              options={COST_CATEGORIES.map((category) => ({
                value: category, label: enumLabel(t, "cat", category),
              }))} />
            <Field label={t.subcategory}>
              <input value={form.subcategory}
                onChange={(e) => setForm(
                  { ...form, subcategory: e.target.value })} /></Field>
            <Field label={t.department}>
              <input value={form.department}
                onChange={(e) => setForm(
                  { ...form, department: e.target.value })} /></Field>
            <SelectField label={t.phase} value={form.phase_id}
              onChange={(value) => setForm({ ...form, phase_id: value })}
              options={phases.map((phase) => ({
                value: phase.id, label: `${phase.code} — ${phase.name}`,
              }))} emptyLabel={t.choose} />
            <Field label={t.date}>
              <input type="date" required value={form.expense_date}
                onChange={(e) => setForm(
                  { ...form, expense_date: e.target.value })} /></Field>
            <Field label={t.description}>
              <input required value={form.description}
                onChange={(e) => setForm(
                  { ...form, description: e.target.value })} /></Field>
            <Field label={t.currency}>
              <input maxLength={3} value={form.currency}
                placeholder={project.currency}
                onChange={(e) => setForm(
                  { ...form, currency: e.target.value.toUpperCase() })} />
            </Field>
            <Field label={t.amount}>
              <input type="number" min="0" step="any" required
                value={form.amount}
                onChange={(e) => setForm(
                  { ...form, amount: e.target.value })} /></Field>
            <Field label={t.taxAmount}>
              <input type="number" min="0" step="any"
                value={form.tax_amount}
                onChange={(e) => setForm(
                  { ...form, tax_amount: e.target.value })} /></Field>
            {membersAvailable ? (
              <SelectField label={t.payeeEmployee}
                value={form.employee_membership_id}
                onChange={(value) => setForm(
                  { ...form, employee_membership_id: value })}
                options={memberOptions(members)} emptyLabel={t.choose} />
            ) : (
              <Field label={`${t.payeeEmployee} (${t.memberIdManual})`}>
                <input value={form.employee_membership_id}
                  onChange={(e) => setForm(
                    { ...form, employee_membership_id: e.target.value })} />
              </Field>
            )}
            <SelectField label={t.supplier} value={form.supplier_id}
              onChange={(value) => setForm({ ...form, supplier_id: value })}
              options={namedOptions(suppliers, (row) => row.name)}
              emptyLabel={t.choose} />
            <SelectField label={t.documentsNotes} value={form.document_id}
              onChange={(value) => setForm({ ...form, document_id: value })}
              options={namedOptions(state.data?.documents || [],
                (row) => row.title)} emptyLabel={t.choose} />
            <Field label={t.documentReference}>
              <input value={form.document_reference}
                onChange={(e) => setForm(
                  { ...form, document_reference: e.target.value })} /></Field>
            <button type="submit" disabled={action.busy}>{t.create}</button>
            <button type="button" onClick={() => setForm(null)}>
              {t.cancel}
            </button>
          </div>
        </form>
      )}

      {decision && (
        <ConfirmDialog t={t} busy={action.busy}
          title={decision.kind === "approve" ? t.approve
            : decision.kind === "reject" ? t.reject
              : decision.kind === "void" ? t.void
                : decision.kind === "prepare-journal"
                  ? t.prepareJournal : t.recordPayment}
          message={`${decision.row.expense_number}: `
            + fmtMoney(decision.row.total_amount, decision.row.currency)}
          confirmLabel={t.confirm}
          reasonLabel={decision.kind === "approve"
            ? t.overrideReason
            : ["reject", "void"].includes(decision.kind)
              ? t.reason : null}
          onCancel={() => setDecision(null)}
          onConfirm={async (reason, extra) => {
            const payloads = {
              approve: cleanPayload({
                over_budget_override_reason: reason,
                expense_account_id: extra.expense_account_id,
              }),
              reject: cleanPayload({ note: reason }),
              void: cleanPayload({ note: reason }),
              "prepare-journal": { period_id: extra.period_id },
              "record-payment": { amount: Number(extra.amount) },
            };
            if (decision.kind === "prepare-journal" && !extra.period_id) {
              action.setError(t.errRequired); return;
            }
            if (decision.kind === "record-payment"
              && !(Number(extra.amount) > 0)) {
              action.setError(t.errAmount); return;
            }
            await action.run(() => expenseAction(
              company.id, project.id, decision.row.id, decision.kind,
              payloads[decision.kind]));
            setDecision(null);
          }}>
          {(extra, setExtra) => (
            <>
              {decision.kind === "approve" && (
                <SelectField label={t.expenseAccount}
                  value={extra.expense_account_id || ""}
                  onChange={(value) => setExtra(
                    { ...extra, expense_account_id: value })}
                  options={namedOptions(state.data?.accounts || [],
                    (row) => `${row.code || ""} ${row.name || ""}`.trim()
                      || shortId(row.id))}
                  emptyLabel={t.choose} />
              )}
              {decision.kind === "prepare-journal" && (
                <SelectField label={t.fiscalPeriod} required
                  value={extra.period_id || ""}
                  onChange={(value) => setExtra(
                    { ...extra, period_id: value })}
                  options={namedOptions(state.data?.periods || [],
                    (row) => row.name || row.code
                      || `${fmtDate(row.start_date)} – `
                        + fmtDate(row.end_date))}
                  emptyLabel={t.choose} />
              )}
              {decision.kind === "record-payment" && (
                <Field label={t.amount}>
                  <input type="number" min="0" step="any" required
                    value={extra.amount || ""}
                    onChange={(e) => setExtra(
                      { ...extra, amount: e.target.value })} />
                </Field>
              )}
            </>
          )}
        </ConfirmDialog>
      )}
    </div>
  );
}

// ------------------------------------------------------------ labour
const emptyLabor = () => ({
  membership_id: "", phase_id: "", department: "", work_date: "",
  hours: "", hourly_rate: "", currency: "", description: "",
});

export function ProjectLabor({ company, t, userRole, project,
  members, membersAvailable }) {
  const canCreate = hasRole(EXPENSE_CREATE_ROLES, userRole);
  const canApprove = hasRole(EXPENSE_APPROVER_ROLES, userRole);
  const canVoid = hasRole(EXPENSE_VOID_ROLES, userRole);
  const canPay = hasRole(EXPENSE_PAYMENT_ROLES, userRole);
  const [statusFilter, setStatusFilter] = useState("");
  const state = useAsync(async () => {
    const [entries, phases] = await Promise.all([
      listLaborEntries(company.id, project.id,
        statusFilter ? { status: statusFilter } : {}),
      listPhases(company.id, project.id).catch(() => []),
    ]);
    return { entries, phases };
  }, [company.id, project.id, statusFilter]);
  const action = useAction(t, state.refresh);
  const [form, setForm] = useState(null);
  const [decision, setDecision] = useState(null);
  const entries = state.data?.entries || [];
  const phases = state.data?.phases || [];

  async function submit(event) {
    event.preventDefault();
    const errors = validateLaborForm(form);
    if (errors.length) {
      action.setError(errors.map((key) => t[key]).join(" | ")); return;
    }
    const payload = cleanPayload({
      ...form, hours: Number(form.hours),
      hourly_rate: Number(form.hourly_rate),
    });
    const result = await action.run(
      () => createLaborEntry(company.id, project.id, payload));
    if (result) setForm(null);
  }

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <Notices t={t} loading={state.loading}
        error={state.error || action.error} success={action.success} />
      <div style={formStyle}>
        <SelectField label={t.status} value={statusFilter}
          onChange={setStatusFilter} emptyLabel={t.all}
          options={EXPENSE_STATUSES.map((status) => ({
            value: status, label: enumLabel(t, "st", status),
          }))} />
        {canCreate && !form && (
          <button type="button" onClick={() => setForm(emptyLabor())}>
            {t.newLabor}
          </button>
        )}
      </div>
      <SortableTable t={t} rows={entries}
        searchKeys={["employee_name", "department", "status"]}
        columns={[
          { key: "employee_name", label: t.employee },
          { key: "work_date", label: t.workDate,
            render: (row) => fmtDate(row.work_date) },
          { key: "phase_id", label: t.phase, sortable: false,
            render: (row) => phases.find(
              (phase) => phase.id === row.phase_id)?.name || "—" },
          { key: "hours", label: t.hours,
            render: (row) => fmtQty(row.hours) },
          { key: "hourly_rate", label: t.hourlyRate,
            render: (row) => fmtMoney(row.hourly_rate, row.currency) },
          { key: "amount", label: t.total,
            render: (row) => fmtMoney(row.amount, row.currency) },
          { key: "paid_amount", label: t.paid,
            render: (row) => fmtMoney(row.paid_amount, row.currency) },
          { key: "outstanding", label: t.outstanding,
            render: (row) => fmtMoney(row.outstanding, row.currency) },
          { key: "status", label: t.status,
            render: (row) => <StatusBadge t={t} value={row.status} /> },
          {
            key: "actions", label: t.actions, sortable: false,
            render: (row) => (
              <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {row.status === "submitted" && canApprove && (
                  <>
                    <button type="button" disabled={action.busy}
                      onClick={() => setDecision(
                        { row, kind: "approve" })}>{t.approve}</button>
                    <button type="button" disabled={action.busy}
                      onClick={() => setDecision(
                        { row, kind: "reject" })}>{t.reject}</button>
                  </>
                )}
                {row.status === "approved" && canPay
                  && Number(row.outstanding) > 0 && (
                  <button type="button" disabled={action.busy}
                    onClick={() => setDecision(
                      { row, kind: "record-payment" })}>
                    {t.recordPayment}
                  </button>
                )}
                {["submitted", "approved"].includes(row.status) && canVoid && (
                  <button type="button" disabled={action.busy}
                    onClick={() => setDecision(
                      { row, kind: "void" })}>{t.void}</button>
                )}
              </span>
            ),
          },
        ]} />
      {form && (
        <form onSubmit={submit} style={cardStyle}>
          <div style={formStyle}>
            {membersAvailable ? (
              <SelectField label={t.employee} required
                value={form.membership_id}
                onChange={(value) => setForm(
                  { ...form, membership_id: value })}
                options={memberOptions(members)} emptyLabel={t.choose} />
            ) : (
              <Field label={`${t.employee} (${t.memberIdManual})`}>
                <input required value={form.membership_id}
                  onChange={(e) => setForm(
                    { ...form, membership_id: e.target.value })} /></Field>
            )}
            <SelectField label={t.phase} value={form.phase_id}
              onChange={(value) => setForm({ ...form, phase_id: value })}
              options={phases.map((phase) => ({
                value: phase.id, label: `${phase.code} — ${phase.name}`,
              }))} emptyLabel={t.choose} />
            <Field label={t.department}>
              <input value={form.department}
                onChange={(e) => setForm(
                  { ...form, department: e.target.value })} /></Field>
            <Field label={t.workDate}>
              <input type="date" required value={form.work_date}
                onChange={(e) => setForm(
                  { ...form, work_date: e.target.value })} /></Field>
            <Field label={t.hours}>
              <input type="number" min="0" max="744" step="any" required
                value={form.hours}
                onChange={(e) => setForm(
                  { ...form, hours: e.target.value })} /></Field>
            <Field label={t.hourlyRate}>
              <input type="number" min="0" step="any" required
                value={form.hourly_rate}
                onChange={(e) => setForm(
                  { ...form, hourly_rate: e.target.value })} /></Field>
            <Field label={t.currency}>
              <input maxLength={3} value={form.currency}
                placeholder={project.currency}
                onChange={(e) => setForm(
                  { ...form, currency: e.target.value.toUpperCase() })} />
            </Field>
            <Field label={t.description}>
              <input value={form.description}
                onChange={(e) => setForm(
                  { ...form, description: e.target.value })} /></Field>
            <span>{t.total}: {fmtMoney(
              (Number(form.hours) || 0) * (Number(form.hourly_rate) || 0),
              form.currency || project.currency)}</span>
            <button type="submit" disabled={action.busy}>{t.create}</button>
            <button type="button" onClick={() => setForm(null)}>
              {t.cancel}
            </button>
          </div>
        </form>
      )}
      {decision && (
        <ConfirmDialog t={t} busy={action.busy}
          title={decision.kind === "approve" ? t.approve
            : decision.kind === "reject" ? t.reject
              : decision.kind === "void" ? t.void : t.recordPayment}
          message={`${decision.row.employee_name || ""}: `
            + fmtMoney(decision.row.amount, decision.row.currency)}
          confirmLabel={t.confirm}
          reasonLabel={decision.kind === "approve"
            ? t.overrideReason
            : ["reject", "void"].includes(decision.kind)
              ? t.reason : null}
          onCancel={() => setDecision(null)}
          onConfirm={async (reason, extra) => {
            if (decision.kind === "record-payment"
              && !(Number(extra.amount) > 0)) {
              action.setError(t.errAmount); return;
            }
            const payload = decision.kind === "record-payment"
              ? { amount: Number(extra.amount) }
              : decision.kind === "approve"
                ? cleanPayload({ over_budget_override_reason: reason })
                : cleanPayload({ note: reason });
            await action.run(() => laborAction(
              company.id, project.id, decision.row.id, decision.kind,
              payload));
            setDecision(null);
          }}>
          {(extra, setExtra) => decision.kind === "record-payment" && (
            <Field label={t.amount}>
              <input type="number" min="0" step="any" required
                value={extra.amount || ""}
                onChange={(e) => setExtra(
                  { ...extra, amount: e.target.value })} />
            </Field>
          )}
        </ConfirmDialog>
      )}
    </div>
  );
}
