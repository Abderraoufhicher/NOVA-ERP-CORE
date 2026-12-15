import React, { useEffect, useState } from "react";
import {
  getBudget, getEstimates, putEstimates, createBudgetRevision,
  budgetRevisionAction, listPhases,
} from "../services/projects";
import {
  COST_CATEGORIES, PROJECT_FINANCE_WRITE_ROLES, BUDGET_APPROVER_ROLES,
  hasRole, fmtMoney, validateBudgetLines, cleanPayload,
} from "./projectHelpers";
import { enumLabel } from "./projectLabels";
import {
  useAsync, useAction, Notices, StatusBadge, SortableTable,
  ConfirmDialog, SelectField, Field, cardStyle, formStyle, fmtDate,
} from "./shared";
import { Metric, KeyValues } from "../OperationsShared";

export function ProjectBudget({ company, t, userRole, project }) {
  const canWrite = hasRole(PROJECT_FINANCE_WRITE_ROLES, userRole);
  const canApprove = hasRole(BUDGET_APPROVER_ROLES, userRole);
  const state = useAsync(async () => {
    const [budget, estimates, phases] = await Promise.all([
      getBudget(company.id, project.id),
      getEstimates(company.id, project.id),
      listPhases(company.id, project.id).catch(() => []),
    ]);
    return { budget, estimates, phases };
  }, [company.id, project.id]);
  const action = useAction(t, state.refresh);
  const [estimateForm, setEstimateForm] = useState({});
  const [revisionForm, setRevisionForm] = useState({
    reason: "", effective_date: "",
    lines: [{ category: "material", phase_id: "", amount: "0" }],
  });
  const [decision, setDecision] = useState(null);
  const budget = state.data?.budget;
  const estimates = state.data?.estimates;
  const phases = state.data?.phases || [];
  const currency = budget?.currency || project.currency;

  useEffect(() => {
    if (estimates?.by_category) setEstimateForm(estimates.by_category);
  }, [estimates]);

  async function saveEstimates(event) {
    event.preventDefault();
    const lines = COST_CATEGORIES.map((category) => ({
      category, amount: Number(estimateForm[category] || 0),
    }));
    if (lines.some((line) => !(line.amount >= 0))) {
      action.setError(t.errAmount); return;
    }
    await action.run(() => putEstimates(company.id, project.id, lines));
  }

  async function submitRevision(event) {
    event.preventDefault();
    const errors = validateBudgetLines(
      revisionForm.lines, revisionForm.reason);
    if (errors.length) {
      action.setError(errors.map((key) => t[key]).join(" | ")); return;
    }
    const payload = cleanPayload({
      reason: revisionForm.reason,
      effective_date: revisionForm.effective_date,
      lines: revisionForm.lines.map((line) => cleanPayload({
        category: line.category, phase_id: line.phase_id,
        amount: Number(line.amount || 0),
      })),
    });
    const result = await action.run(
      () => createBudgetRevision(company.id, project.id, payload));
    if (result) {
      setRevisionForm({
        reason: "", effective_date: "",
        lines: [{ category: "material", phase_id: "", amount: "0" }],
      });
    }
  }

  const categoryRows = COST_CATEGORIES.map((category) => ({
    category,
    estimated: budget?.estimated_by_category?.[category],
    budget: budget?.budget_by_category?.[category],
    committed: budget?.committed_by_category?.[category],
    actual: budget?.actual_by_category?.[category],
  }));

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <Notices t={t} loading={state.loading}
        error={state.error || action.error} success={action.success} />
      {budget && (
        <>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
            <Metric label={t.approvedBudget}
              value={fmtMoney(budget.approved_budget, currency)} />
            <Metric label={t.estimatedCost}
              value={fmtMoney(budget.estimated_total, currency)} />
            <Metric label={t.committed}
              value={fmtMoney(budget.committed, currency)} />
            <Metric label={t.committedRemaining}
              value={fmtMoney(budget.committed_remaining, currency)} />
            <Metric label={t.actual}
              value={fmtMoney(budget.actual, currency)}
              hint={`${t.actualSource}: ${budget.actual_source}`} />
            <Metric label={t.remaining}
              value={fmtMoney(budget.remaining, currency)} />
            <Metric label={t.forecast}
              value={fmtMoney(budget.forecast_at_completion, currency)} />
            <Metric label={t.variance}
              value={fmtMoney(budget.variance, currency)} />
            <Metric label={t.utilization}
              value={budget.utilization_percent ?? "—"} />
          </div>
          {(budget.alerts || []).length > 0 && (
            <div role="alert" style={{ color: "#b26a00" }}>
              {t.alerts}: {budget.alerts
                .map((alert) => enumLabel(t, "alert", alert)).join(", ")}
            </div>
          )}
          <h3 style={{ margin: 0 }}>{t.byCategory}</h3>
          <SortableTable t={t} rows={categoryRows}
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
          <KeyValues entries={[
            [t.unallocated, fmtMoney(budget.budget_unallocated, currency)],
            [t.budgetByPhase, Object.entries(budget.budget_by_phase || {})
              .map(([phaseId, amount]) => {
                const phase = phases.find((row) => row.id === phaseId);
                return `${phase ? phase.name : phaseId.slice(0, 8)}: `
                  + fmtMoney(amount, currency);
              }).join(" · ") || "—"],
          ]} />
        </>
      )}

      <form onSubmit={saveEstimates} style={cardStyle}>
        <h3 style={{ margin: 0 }}>{t.estimates}</h3>
        <div style={formStyle}>
          {COST_CATEGORIES.map((category) => (
            <Field key={category} label={enumLabel(t, "cat", category)}>
              <input type="number" min="0" step="any"
                disabled={!canWrite}
                value={estimateForm[category] ?? "0"}
                onChange={(e) => setEstimateForm(
                  { ...estimateForm, [category]: e.target.value })} />
            </Field>
          ))}
          {canWrite && (
            <button type="submit" disabled={action.busy}>
              {t.saveEstimates}
            </button>
          )}
        </div>
      </form>

      <h3 style={{ margin: 0 }}>{t.revisions}</h3>
      <SortableTable t={t} rows={budget?.revisions || []}
        searchKeys={["reason", "status", "revision_type"]}
        columns={[
          { key: "revision_number", label: t.revisionNumber },
          { key: "revision_type", label: t.kind,
            render: (row) => enumLabel(t, "st", row.revision_type) },
          { key: "status", label: t.status,
            render: (row) => <StatusBadge t={t} value={row.status} /> },
          { key: "reason", label: t.reason },
          { key: "total_before", label: t.totalBefore,
            render: (row) => fmtMoney(row.total_before, currency) },
          { key: "total_after", label: t.totalAfter,
            render: (row) => fmtMoney(row.total_after, currency) },
          { key: "change", label: t.change,
            render: (row) => fmtMoney(row.change, currency) },
          { key: "effective_date", label: t.effectiveDate,
            render: (row) => fmtDate(row.effective_date) },
          { key: "lines", label: t.lines, sortable: false,
            render: (row) => (row.lines || []).map((line) => {
              const phase = phases.find((entry) => entry.id === line.phase_id);
              return `${enumLabel(t, "cat", line.category)}`
                + `${phase ? `/${phase.code}` : ""}: `
                + fmtMoney(line.amount, currency);
            }).join(" · ") },
          {
            key: "actions", label: t.actions, sortable: false,
            render: (row) => (
              <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {row.status === "draft" && canWrite && (
                  <button type="button" disabled={action.busy}
                    onClick={() => action.run(() => budgetRevisionAction(
                      company.id, project.id, row.id, "submit"))}>
                    {t.submit}
                  </button>
                )}
                {row.status === "pending" && canApprove && (
                  <>
                    <button type="button" disabled={action.busy}
                      onClick={() => setDecision(
                        { row, kind: "approve" })}>{t.approve}</button>
                    <button type="button" disabled={action.busy}
                      onClick={() => setDecision(
                        { row, kind: "reject" })}>{t.reject}</button>
                  </>
                )}
              </span>
            ),
          },
        ]} />

      {canWrite && (
        <form onSubmit={submitRevision} style={cardStyle}>
          <h3 style={{ margin: 0 }}>{t.newRevision}</h3>
          <div style={formStyle}>
            <Field label={t.reason}>
              <input required value={revisionForm.reason}
                onChange={(e) => setRevisionForm(
                  { ...revisionForm, reason: e.target.value })} />
            </Field>
            <Field label={t.effectiveDate}>
              <input type="date" value={revisionForm.effective_date}
                onChange={(e) => setRevisionForm(
                  { ...revisionForm, effective_date: e.target.value })} />
            </Field>
          </div>
          {revisionForm.lines.map((line, index) => (
            <div key={index} style={formStyle}>
              <SelectField label={t.category} includeEmpty={false}
                value={line.category}
                onChange={(value) => {
                  const lines = [...revisionForm.lines];
                  lines[index] = { ...line, category: value };
                  setRevisionForm({ ...revisionForm, lines });
                }}
                options={COST_CATEGORIES.map((category) => ({
                  value: category, label: enumLabel(t, "cat", category),
                }))} />
              <SelectField label={t.phase} value={line.phase_id}
                onChange={(value) => {
                  const lines = [...revisionForm.lines];
                  lines[index] = { ...line, phase_id: value };
                  setRevisionForm({ ...revisionForm, lines });
                }}
                options={phases.map((phase) => ({
                  value: phase.id, label: `${phase.code} — ${phase.name}`,
                }))} emptyLabel={t.choose} />
              <Field label={t.amount}>
                <input type="number" min="0" step="any" required
                  value={line.amount}
                  onChange={(e) => {
                    const lines = [...revisionForm.lines];
                    lines[index] = { ...line, amount: e.target.value };
                    setRevisionForm({ ...revisionForm, lines });
                  }} />
              </Field>
              <button type="button" disabled={revisionForm.lines.length <= 1}
                onClick={() => setRevisionForm({
                  ...revisionForm,
                  lines: revisionForm.lines.filter((_, i) => i !== index),
                })}>{t.removeLine}</button>
            </div>
          ))}
          <div style={formStyle}>
            <button type="button" onClick={() => setRevisionForm({
              ...revisionForm,
              lines: [...revisionForm.lines,
                { category: "material", phase_id: "", amount: "0" }],
            })}>{t.addLine}</button>
            <button type="submit" disabled={action.busy}>{t.create}</button>
          </div>
        </form>
      )}

      {decision && (
        <ConfirmDialog t={t} busy={action.busy}
          title={decision.kind === "approve" ? t.approve : t.reject}
          message={`${t.revisionNumber} ${decision.row.revision_number}: `
            + `${fmtMoney(decision.row.total_before, currency)} → `
            + fmtMoney(decision.row.total_after, currency)}
          confirmLabel={decision.kind === "approve" ? t.approve : t.reject}
          reasonLabel={t.decisionNote}
          onCancel={() => setDecision(null)}
          onConfirm={async (note) => {
            await action.run(() => budgetRevisionAction(
              company.id, project.id, decision.row.id, decision.kind,
              cleanPayload({ note })));
            setDecision(null);
          }} />
      )}
    </div>
  );
}
