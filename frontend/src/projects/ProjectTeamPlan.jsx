import React, { useState } from "react";
import {
  listTeam, addTeamMember, updateTeamMember, endTeamAssignment,
  getProjectPlan, createPhase, updatePhase, deletePhase,
  createMilestone, updateMilestone, deleteMilestone,
} from "../services/projects";
import {
  TEAM_ROLES, PHASE_STATUSES, MILESTONE_STATUSES, PROJECT_MANAGE_ROLES,
  hasRole, cleanPayload, fmtMoney,
} from "./projectHelpers";
import { enumLabel } from "./projectLabels";
import {
  useAsync, useAction, Notices, StatusBadge, SortableTable,
  ConfirmDialog, SelectField, Field, cardStyle, formStyle,
  fmtDate, memberOptions, Bar,
} from "./shared";

const emptyTeam = {
  membership_id: "", role_on_project: "member", responsibilities: "",
  allocation_percent: "100", start_date: "", end_date: "",
};

export function ProjectTeam({ company, t, userRole, project, members,
  membersAvailable }) {
  const canManage = hasRole(PROJECT_MANAGE_ROLES, userRole);
  const state = useAsync(
    () => listTeam(company.id, project.id), [company.id, project.id]);
  const [form, setForm] = useState(emptyTeam);
  const [editing, setEditing] = useState(null);
  const [confirmEnd, setConfirmEnd] = useState(null);
  const action = useAction(t, state.refresh);
  const rows = state.data || [];

  async function submit(event) {
    event.preventDefault();
    const payload = cleanPayload({
      ...form,
      allocation_percent: Number(form.allocation_percent),
    });
    const result = await action.run(() => (editing
      ? updateTeamMember(company.id, project.id, editing.id, payload)
      : addTeamMember(company.id, project.id, payload)));
    if (result) { setForm(emptyTeam); setEditing(null); }
  }

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <Notices t={t} loading={state.loading}
        error={state.error || action.error} success={action.success} />
      <SortableTable t={t} rows={rows}
        searchKeys={["name", "email", "role_on_project", "department"]}
        columns={[
          { key: "name", label: t.member,
            render: (row) => row.name || row.email || row.membership_id },
          { key: "role_on_project", label: t.roleOnProject,
            render: (row) => enumLabel(t, "team", row.role_on_project) },
          { key: "department", label: t.department },
          { key: "allocation_percent", label: t.allocation,
            render: (row) => `${row.allocation_percent}%` },
          { key: "start_date", label: t.startDate,
            render: (row) => fmtDate(row.start_date) },
          { key: "end_date", label: t.endDate,
            render: (row) => fmtDate(row.end_date) },
          { key: "is_active", label: t.status, sortable: false,
            render: (row) => (row.is_active ? t.active : t.inactive) },
          { key: "responsibilities", label: t.responsibilities },
          ...(canManage ? [{
            key: "actions", label: t.actions, sortable: false,
            render: (row) => (
              <span style={{ display: "flex", gap: 6 }}>
                <button type="button" disabled={action.busy}
                  onClick={() => {
                    setEditing(row);
                    setForm({
                      membership_id: row.membership_id,
                      role_on_project: row.role_on_project,
                      responsibilities: row.responsibilities || "",
                      allocation_percent: row.allocation_percent,
                      start_date: row.start_date || "",
                      end_date: row.end_date || "",
                    });
                  }}>{t.edit}</button>
                {row.is_active && (
                  <button type="button" disabled={action.busy}
                    onClick={() => setConfirmEnd(row)}>
                    {t.endAssignment}
                  </button>
                )}
              </span>
            ),
          }] : []),
        ]} />
      {canManage && (
        <form onSubmit={submit} style={{ ...cardStyle }}>
          <h3 style={{ margin: 0 }}>{t.addMember}</h3>
          {!membersAvailable && <p style={{ margin: 0 }}>{t.pickerUnavailable}</p>}
          <div style={formStyle}>
            {membersAvailable && !editing ? (
              <SelectField label={t.member} required
                value={form.membership_id}
                onChange={(value) => setForm({ ...form, membership_id: value })}
                options={memberOptions(members)} emptyLabel={t.choose} />
            ) : (
              <Field label={t.memberIdManual}>
                <input required disabled={Boolean(editing)}
                  value={form.membership_id}
                  onChange={(e) => setForm(
                    { ...form, membership_id: e.target.value })} />
              </Field>
            )}
            <SelectField label={t.roleOnProject} includeEmpty={false}
              value={form.role_on_project}
              onChange={(value) => setForm(
                { ...form, role_on_project: value })}
              options={TEAM_ROLES.map((role) => ({
                value: role, label: enumLabel(t, "team", role),
              }))} />
            <Field label={t.allocation}>
              <input type="number" min="0.01" max="100" step="any" required
                value={form.allocation_percent}
                onChange={(e) => setForm(
                  { ...form, allocation_percent: e.target.value })} />
            </Field>
            <Field label={t.startDate}>
              <input type="date" value={form.start_date}
                onChange={(e) => setForm(
                  { ...form, start_date: e.target.value })} />
            </Field>
            <Field label={t.endDate}>
              <input type="date" value={form.end_date}
                onChange={(e) => setForm(
                  { ...form, end_date: e.target.value })} />
            </Field>
            <Field label={t.responsibilities}>
              <input value={form.responsibilities}
                onChange={(e) => setForm(
                  { ...form, responsibilities: e.target.value })} />
            </Field>
            <button type="submit" disabled={action.busy}>
              {editing ? t.save : t.addMember}
            </button>
            {editing && (
              <button type="button" onClick={() => {
                setEditing(null); setForm(emptyTeam);
              }}>{t.cancel}</button>
            )}
          </div>
        </form>
      )}
      {confirmEnd && (
        <ConfirmDialog t={t} busy={action.busy}
          message={`${t.endAssignment}: ${confirmEnd.name || confirmEnd.membership_id}`}
          confirmLabel={t.endAssignment}
          onCancel={() => setConfirmEnd(null)}
          onConfirm={async () => {
            await action.run(() => endTeamAssignment(
              company.id, project.id, confirmEnd.id));
            setConfirmEnd(null);
          }} />
      )}
    </div>
  );
}

const emptyPhase = {
  code: "", name: "", description: "", sequence: "0",
  status: "not_started", planned_start_date: "", planned_end_date: "",
  budget_amount: "0", progress_percent: "0", weight_percent: "0",
  predecessor_phase_id: "", lag_days: "0", lead_membership_id: "",
  assignee_membership_ids: [],
};
const emptyMilestone = {
  name: "", description: "", phase_id: "", due_date: "",
  status: "pending", budget_amount: "0", progress_percent: "0",
  predecessor_milestone_id: "", assignee_membership_ids: [],
};

function AssigneePicker({ t, members, membersAvailable, value, onChange }) {
  if (!membersAvailable) {
    return (
      <Field label={`${t.assignees} (${t.memberIdManual})`}>
        <input value={value.join(",")}
          placeholder="id1,id2"
          onChange={(e) => onChange(e.target.value.split(",")
            .map((entry) => entry.trim()).filter(Boolean))} />
      </Field>
    );
  }
  return (
    <Field label={t.assignees}>
      <select multiple size={Math.min(5, Math.max(2, members.length))}
        value={value}
        onChange={(e) => onChange(
          [...e.target.selectedOptions].map((option) => option.value))}>
        {memberOptions(members).map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </Field>
  );
}

export function ProjectPlan({ company, t, userRole, project, members,
  membersAvailable }) {
  const canManage = hasRole(PROJECT_MANAGE_ROLES, userRole);
  // Assigned engineers/employees may report progress; server enforces
  // assignee-only. Offer progress editing to scoped roles too.
  const canProgress = canManage
    || ["project_engineer", "employee"].includes(userRole);
  const state = useAsync(
    () => getProjectPlan(company.id, project.id), [company.id, project.id]);
  const [phaseForm, setPhaseForm] = useState(emptyPhase);
  const [editingPhase, setEditingPhase] = useState(null);
  const [milestoneForm, setMilestoneForm] = useState(emptyMilestone);
  const [editingMilestone, setEditingMilestone] = useState(null);
  const [confirmDelete, setConfirmDelete] = useState(null);
  const action = useAction(t, state.refresh);
  const plan = state.data || {};
  const phases = plan.phases || [];
  const milestones = plan.milestones || [];
  const phaseOptions = phases.map((phase) => ({
    value: phase.id, label: `${phase.code} — ${phase.name}`,
  }));

  async function submitPhase(event) {
    event.preventDefault();
    const payload = !canManage && editingPhase
      ? { status: phaseForm.status,
          progress_percent: Number(phaseForm.progress_percent || 0) }
      : cleanPayload({
      ...phaseForm,
      sequence: Number(phaseForm.sequence || 0),
      lag_days: Number(phaseForm.lag_days || 0),
      budget_amount: Number(phaseForm.budget_amount || 0),
      progress_percent: Number(phaseForm.progress_percent || 0),
      weight_percent: Number(phaseForm.weight_percent || 0),
      });
    const result = await action.run(() => (editingPhase
      ? updatePhase(company.id, project.id, editingPhase.id, payload)
      : createPhase(company.id, project.id, payload)));
    if (result) { setPhaseForm(emptyPhase); setEditingPhase(null); }
  }

  async function submitMilestone(event) {
    event.preventDefault();
    const payload = !canManage && editingMilestone
      ? { status: milestoneForm.status,
          progress_percent: Number(milestoneForm.progress_percent || 0) }
      : cleanPayload({
      ...milestoneForm,
      budget_amount: Number(milestoneForm.budget_amount || 0),
      progress_percent: Number(milestoneForm.progress_percent || 0),
      });
    const result = await action.run(() => (editingMilestone
      ? updateMilestone(company.id, project.id, editingMilestone.id, payload)
      : createMilestone(company.id, project.id, payload)));
    if (result) {
      setMilestoneForm(emptyMilestone); setEditingMilestone(null);
    }
  }

  const progressCell = (row) => (
    <span style={{ display: "grid", gap: 2 }}>
      <Bar percent={row.progress_percent} />
      <span>{row.progress_percent}%</span>
    </span>
  );

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <Notices t={t} loading={state.loading}
        error={state.error || action.error} success={action.success} />
      <div style={formStyle}>
        <span>{t.weightedProgress}: <strong>
          {plan.weighted_progress_percent ?? "—"}%</strong></span>
        <span>{t.weight}: {plan.phase_weight_total_percent ?? "—"}%</span>
        {plan.phase_budget_total !== null
          && plan.phase_budget_total !== undefined && (
          <span>{t.budgetAmount}: {fmtMoney(
            plan.phase_budget_total, plan.currency)}
            {" / "}{fmtMoney(plan.approved_budget, plan.currency)}</span>
        )}
        {plan.financials_restricted && <span>{t.financialsRestricted}</span>}
      </div>

      <h3 style={{ margin: 0 }}>{t.phase}</h3>
      <SortableTable t={t} rows={phases}
        searchKeys={["code", "name", "status"]}
        columns={[
          { key: "sequence", label: t.sequence },
          { key: "code", label: t.code },
          { key: "name", label: t.name },
          { key: "status", label: t.status,
            render: (row) => <StatusBadge t={t} value={row.status} /> },
          { key: "planned_start_date", label: t.plannedStart,
            render: (row) => fmtDate(row.planned_start_date) },
          { key: "planned_end_date", label: t.plannedEnd,
            render: (row) => fmtDate(row.planned_end_date) },
          { key: "progress_percent", label: t.progress,
            render: progressCell },
          { key: "weight_percent", label: t.weight,
            render: (row) => `${row.weight_percent}%` },
          ...(plan.financials_restricted ? [] : [{
            key: "budget_amount", label: t.budgetAmount,
            render: (row) => fmtMoney(row.budget_amount, plan.currency),
          }]),
          { key: "assignees", label: t.assignees, sortable: false,
            render: (row) => (row.assignees || [])
              .map((entry) => entry.name || entry.membership_id)
              .join(", ") || "—" },
          ...(canProgress ? [{
            key: "actions", label: t.actions, sortable: false,
            render: (row) => (
              <span style={{ display: "flex", gap: 6 }}>
                <button type="button" disabled={action.busy}
                  onClick={() => {
                    setEditingPhase(row);
                    setPhaseForm({
                      ...emptyPhase, ...row,
                      planned_start_date: row.planned_start_date || "",
                      planned_end_date: row.planned_end_date || "",
                      predecessor_phase_id: row.predecessor_phase_id || "",
                      lead_membership_id: row.lead_membership_id || "",
                      assignee_membership_ids: (row.assignees || [])
                        .map((entry) => entry.membership_id),
                    });
                  }}>{t.edit}</button>
                {canManage && (
                  <button type="button" disabled={action.busy}
                    onClick={() => setConfirmDelete(
                      { kind: "phase", row })}>{t.delete}</button>
                )}
              </span>
            ),
          }] : []),
        ]} />

      {canManage && (
        <form onSubmit={submitPhase} style={cardStyle}>
          <h4 style={{ margin: 0 }}>{t.addPhase}</h4>
          <div style={formStyle}>
            <Field label={t.code}><input required value={phaseForm.code}
              onChange={(e) => setPhaseForm(
                { ...phaseForm, code: e.target.value })} /></Field>
            <Field label={t.name}><input required value={phaseForm.name}
              onChange={(e) => setPhaseForm(
                { ...phaseForm, name: e.target.value })} /></Field>
            <Field label={t.sequence}>
              <input type="number" min="0" value={phaseForm.sequence}
                onChange={(e) => setPhaseForm(
                  { ...phaseForm, sequence: e.target.value })} /></Field>
            <SelectField label={t.status} includeEmpty={false}
              value={phaseForm.status}
              onChange={(value) => setPhaseForm(
                { ...phaseForm, status: value })}
              options={PHASE_STATUSES.map((status) => ({
                value: status, label: enumLabel(t, "st", status),
              }))} />
            <Field label={t.plannedStart}>
              <input type="date" value={phaseForm.planned_start_date}
                onChange={(e) => setPhaseForm(
                  { ...phaseForm, planned_start_date: e.target.value })} />
            </Field>
            <Field label={t.plannedEnd}>
              <input type="date" value={phaseForm.planned_end_date}
                onChange={(e) => setPhaseForm(
                  { ...phaseForm, planned_end_date: e.target.value })} />
            </Field>
            <Field label={t.budgetAmount}>
              <input type="number" min="0" step="any"
                value={phaseForm.budget_amount}
                onChange={(e) => setPhaseForm(
                  { ...phaseForm, budget_amount: e.target.value })} />
            </Field>
            <Field label={t.progress}>
              <input type="number" min="0" max="100" step="any"
                value={phaseForm.progress_percent}
                onChange={(e) => setPhaseForm(
                  { ...phaseForm, progress_percent: e.target.value })} />
            </Field>
            <Field label={t.weight}>
              <input type="number" min="0" max="100" step="any"
                value={phaseForm.weight_percent}
                onChange={(e) => setPhaseForm(
                  { ...phaseForm, weight_percent: e.target.value })} />
            </Field>
            <SelectField label={t.predecessor}
              value={phaseForm.predecessor_phase_id}
              onChange={(value) => setPhaseForm(
                { ...phaseForm, predecessor_phase_id: value })}
              options={phaseOptions.filter(
                (option) => option.value !== editingPhase?.id)}
              emptyLabel={t.choose} />
            <Field label={t.lagDays}>
              <input type="number" min="0" value={phaseForm.lag_days}
                onChange={(e) => setPhaseForm(
                  { ...phaseForm, lag_days: e.target.value })} /></Field>
            {membersAvailable ? (
              <SelectField label={t.lead} value={phaseForm.lead_membership_id}
                onChange={(value) => setPhaseForm(
                  { ...phaseForm, lead_membership_id: value })}
                options={memberOptions(members)} emptyLabel={t.choose} />
            ) : (
              <Field label={`${t.lead} (${t.memberIdManual})`}>
                <input value={phaseForm.lead_membership_id}
                  onChange={(e) => setPhaseForm(
                    { ...phaseForm, lead_membership_id: e.target.value })} />
              </Field>
            )}
            <AssigneePicker t={t} members={members}
              membersAvailable={membersAvailable}
              value={phaseForm.assignee_membership_ids}
              onChange={(value) => setPhaseForm(
                { ...phaseForm, assignee_membership_ids: value })} />
            <Field label={t.description}>
              <input value={phaseForm.description || ""}
                onChange={(e) => setPhaseForm(
                  { ...phaseForm, description: e.target.value })} />
            </Field>
            <button type="submit" disabled={action.busy}>
              {editingPhase ? t.save : t.addPhase}
            </button>
            {editingPhase && (
              <button type="button" onClick={() => {
                setEditingPhase(null); setPhaseForm(emptyPhase);
              }}>{t.cancel}</button>
            )}
          </div>
        </form>
      )}
      {!canManage && canProgress && editingPhase && (
        <form onSubmit={submitPhase} style={cardStyle}>
          <h4 style={{ margin: 0 }}>{editingPhase.code} — {t.progress}</h4>
          <div style={formStyle}>
            <SelectField label={t.status} includeEmpty={false}
              value={phaseForm.status}
              onChange={(value) => setPhaseForm(
                { ...phaseForm, status: value })}
              options={PHASE_STATUSES.map((status) => ({
                value: status, label: enumLabel(t, "st", status),
              }))} />
            <Field label={t.progress}>
              <input type="number" min="0" max="100" step="any"
                value={phaseForm.progress_percent}
                onChange={(e) => setPhaseForm(
                  { ...phaseForm, progress_percent: e.target.value })} />
            </Field>
            <button type="submit" disabled={action.busy}>{t.save}</button>
            <button type="button" onClick={() => setEditingPhase(null)}>
              {t.cancel}
            </button>
          </div>
        </form>
      )}

      <h3 style={{ margin: 0 }}>{t.milestone}</h3>
      <SortableTable t={t} rows={milestones}
        searchKeys={["name", "status"]}
        columns={[
          { key: "name", label: t.name },
          { key: "phase_id", label: t.phase, sortable: false,
            render: (row) => phases.find((phase) => phase.id === row.phase_id)
              ?.name || "—" },
          { key: "due_date", label: t.dueDate,
            render: (row) => fmtDate(row.due_date) },
          { key: "status", label: t.status,
            render: (row) => <StatusBadge t={t} value={row.status} /> },
          { key: "progress_percent", label: t.progress,
            render: progressCell },
          ...(plan.financials_restricted ? [] : [{
            key: "budget_amount", label: t.budgetAmount,
            render: (row) => fmtMoney(row.budget_amount, plan.currency),
          }]),
          { key: "assignees", label: t.assignees, sortable: false,
            render: (row) => (row.assignees || [])
              .map((entry) => entry.name || entry.membership_id)
              .join(", ") || "—" },
          ...(canProgress ? [{
            key: "actions", label: t.actions, sortable: false,
            render: (row) => (
              <span style={{ display: "flex", gap: 6 }}>
                <button type="button" disabled={action.busy}
                  onClick={() => {
                    setEditingMilestone(row);
                    setMilestoneForm({
                      ...emptyMilestone, ...row,
                      phase_id: row.phase_id || "",
                      due_date: row.due_date || "",
                      predecessor_milestone_id:
                        row.predecessor_milestone_id || "",
                      assignee_membership_ids: (row.assignees || [])
                        .map((entry) => entry.membership_id),
                    });
                  }}>{t.edit}</button>
                {canManage && (
                  <button type="button" disabled={action.busy}
                    onClick={() => setConfirmDelete(
                      { kind: "milestone", row })}>{t.delete}</button>
                )}
              </span>
            ),
          }] : []),
        ]} />

      {(canManage || editingMilestone) && (
        <form onSubmit={submitMilestone} style={cardStyle}>
          <h4 style={{ margin: 0 }}>{t.addMilestone}</h4>
          <div style={formStyle}>
            <Field label={t.name}>
              <input required disabled={!canManage}
                value={milestoneForm.name}
                onChange={(e) => setMilestoneForm(
                  { ...milestoneForm, name: e.target.value })} /></Field>
            <SelectField label={t.phase} value={milestoneForm.phase_id}
              onChange={(value) => setMilestoneForm(
                { ...milestoneForm, phase_id: value })}
              options={phaseOptions} emptyLabel={t.choose} />
            <Field label={t.dueDate}>
              <input type="date" value={milestoneForm.due_date}
                onChange={(e) => setMilestoneForm(
                  { ...milestoneForm, due_date: e.target.value })} /></Field>
            <SelectField label={t.status} includeEmpty={false}
              value={milestoneForm.status}
              onChange={(value) => setMilestoneForm(
                { ...milestoneForm, status: value })}
              options={MILESTONE_STATUSES.map((status) => ({
                value: status, label: enumLabel(t, "st", status),
              }))} />
            <Field label={t.progress}>
              <input type="number" min="0" max="100" step="any"
                value={milestoneForm.progress_percent}
                onChange={(e) => setMilestoneForm(
                  { ...milestoneForm, progress_percent: e.target.value })} />
            </Field>
            {canManage && (
              <>
                <Field label={t.budgetAmount}>
                  <input type="number" min="0" step="any"
                    value={milestoneForm.budget_amount}
                    onChange={(e) => setMilestoneForm(
                      { ...milestoneForm, budget_amount: e.target.value })} />
                </Field>
                <SelectField label={t.predecessor}
                  value={milestoneForm.predecessor_milestone_id}
                  onChange={(value) => setMilestoneForm(
                    { ...milestoneForm, predecessor_milestone_id: value })}
                  options={milestones
                    .filter((row) => row.id !== editingMilestone?.id)
                    .map((row) => ({ value: row.id, label: row.name }))}
                  emptyLabel={t.choose} />
                <AssigneePicker t={t} members={members}
                  membersAvailable={membersAvailable}
                  value={milestoneForm.assignee_membership_ids}
                  onChange={(value) => setMilestoneForm(
                    { ...milestoneForm, assignee_membership_ids: value })} />
              </>
            )}
            <button type="submit" disabled={action.busy}>
              {editingMilestone ? t.save : t.addMilestone}
            </button>
            {editingMilestone && (
              <button type="button" onClick={() => {
                setEditingMilestone(null);
                setMilestoneForm(emptyMilestone);
              }}>{t.cancel}</button>
            )}
          </div>
        </form>
      )}

      {confirmDelete && (
        <ConfirmDialog t={t} busy={action.busy} confirmLabel={t.delete}
          message={`${t.delete}: ${confirmDelete.row.name}`}
          onCancel={() => setConfirmDelete(null)}
          onConfirm={async () => {
            await action.run(() => (confirmDelete.kind === "phase"
              ? deletePhase(company.id, project.id, confirmDelete.row.id)
              : deleteMilestone(
                company.id, project.id, confirmDelete.row.id)));
            setConfirmDelete(null);
          }} />
      )}
    </div>
  );
}
