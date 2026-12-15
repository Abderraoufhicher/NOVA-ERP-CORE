import React, { useState } from "react";
import {
  listProjects, getProjectsDashboard, getPortfolio, getProject,
  createProject, updateProject, transitionProject, deleteProject,
  listCostCenters, createCostCenter, updateCostCenter,
  getMyAssignments, getProjectMemberPicker,
} from "./services/projects";
import { getSuppliers, getARCustomers } from "./services/api";
import {
  PROJECT_STATUSES, PROJECT_CREATE_ROLES, PROJECT_MANAGE_ROLES,
  PROJECT_DELETE_ROLES, COST_CENTER_WRITE_ROLES, POLICY_READ_ROLES,
  hasRole, canSeeFinancials, isScopedRole, cleanPayload, fmtMoney,
  validateProjectForm, isProjectReadOnly,
} from "./projects/projectHelpers";
import { labelsFor, enumLabel } from "./projects/projectLabels";
import {
  useAsync, useAction, Notices, StatusBadge, SortableTable,
  ConfirmDialog, SelectField, Field, cardStyle, formStyle,
  fmtDate, memberOptions, namedOptions, optional, Bar,
} from "./projects/shared";
import { Tabs, Metric, KeyValues } from "./OperationsShared";
import { ProjectTeam, ProjectPlan } from "./projects/ProjectTeamPlan";
import { ProjectBudget } from "./projects/ProjectBudget";
import {
  ProjectMaterialRequests, ApprovalInbox, ApprovalPolicies,
} from "./projects/ProjectMaterialRequests";
import {
  ProjectMaterials, ProjectExpenses, ProjectLabor,
} from "./projects/ProjectMaterialsFinance";
import {
  ProjectFinancials, ProjectProcurement, ProjectReports,
  ProjectDocumentsNotes, ProjectActivity,
} from "./projects/ProjectFinancialsReports";

// Project Management workspace (Batch 4): portfolio dashboard,
// directory, create/edit, detail with team/plan/budget/material
// requests/procurement/materials/expenses/labour/financials/activity/
// documents tabs, approval inbox + policies, reports, cost centers.
// Every action calls the real API; money fields render only when the
// API returns them (server redacts for engineer/employee/warehouse).
const emptyProject = () => ({
  project_code: "", name: "", description: "", manager_user_id: "",
  customer_id: "", client_name: "", status: "draft", start_date: "",
  end_date: "", actual_start_date: "", actual_end_date: "",
  contract_value: "0", approved_budget: "0", estimated_cost: "0",
  currency: "", completion_percent: "0", tender_reference: "",
  project_type: "", category: "", location: "", cost_center_ids: [],
});

export default function ProjectsWorkspace({
  company, language = "en", userRole,
}) {
  const t = labelsFor(language);
  const financial = canSeeFinancials(userRole);
  const canCreate = hasRole(PROJECT_CREATE_ROLES, userRole);
  const canManage = hasRole(PROJECT_MANAGE_ROLES, userRole);
  const [view, setView] = useState("dashboard");
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedId, setSelectedId] = useState(null);
  const [detailTab, setDetailTab] = useState("overview");
  const [projectForm, setProjectForm] = useState(null);
  const [editingProject, setEditingProject] = useState(null);
  const [confirm, setConfirm] = useState(null);
  const [centerForm, setCenterForm] = useState(
    { code: "", name: "", description: "" });
  const [editingCenter, setEditingCenter] = useState(null);

  const state = useAsync(async () => {
    const params = statusFilter ? { status: statusFilter } : {};
    const [dashboard, portfolio, directory, centers, members,
      suppliers, customers, assignments] = await Promise.all([
      getProjectsDashboard(company.id, params),
      financial
        ? optional(() => getPortfolio(company.id, params))
        : Promise.resolve({ rows: null }),
      listProjects(company.id, params),
      optional(() => listCostCenters(company.id)),
      optional(() => getProjectMemberPicker(company.id)),
      optional(() => getSuppliers(company.id)),
      optional(() => getARCustomers(company.id)),
      isScopedRole(userRole)
        ? optional(() => getMyAssignments(company.id))
        : Promise.resolve({ rows: null }),
    ]);
    return {
      dashboard, portfolio: portfolio.rows, directory,
      centers: centers.rows, members: members.rows,
      membersAvailable: members.available,
      suppliers: suppliers.rows, customers: customers.rows,
      assignments: assignments.rows,
    };
  }, [company.id, statusFilter, financial, userRole]);
  const action = useAction(t, state.refresh);

  const detailState = useAsync(async () => {
    if (!selectedId) return null;
    return getProject(company.id, selectedId);
  }, [company.id, selectedId]);
  const detailAction = useAction(t, async () => {
    await detailState.refresh();
    await state.refresh();
  });

  const dashboardRows = state.data?.dashboard?.projects || [];
  const portfolio = state.data?.portfolio;
  const directory = state.data?.directory || [];
  const centers = state.data?.centers || [];
  const members = state.data?.members || [];
  const suppliers = state.data?.suppliers || [];
  const customers = state.data?.customers || [];
  const detail = detailState.data;

  function openProject(projectId, tab = "overview") {
    setSelectedId(projectId);
    setDetailTab(tab);
    setView("detail");
  }

  function startEdit(project) {
    setEditingProject(project);
    setProjectForm({
      ...emptyProject(), ...project,
      manager_user_id: project.manager_user_id ?? "",
      customer_id: project.customer_id || "",
      client_name: project.client_name || "",
      description: project.description || "",
      start_date: project.start_date || "",
      end_date: project.end_date || "",
      actual_start_date: project.actual_start_date || "",
      actual_end_date: project.actual_end_date || "",
      tender_reference: project.tender_reference || "",
      project_type: project.project_type || "",
      category: project.category || "",
      location: project.location || "",
      cost_center_ids: (project.cost_centers || []).map((row) => row.id),
    });
    setView("form");
  }

  async function submitProject(event) {
    event.preventDefault();
    const errors = validateProjectForm(projectForm);
    if (errors.length) {
      action.setError(errors.map((key) => t[key]).join(" | ")); return;
    }
    const payload = cleanPayload({
      ...projectForm,
      manager_user_id: projectForm.manager_user_id
        ? Number(projectForm.manager_user_id) : "",
      contract_value: Number(projectForm.contract_value || 0),
      approved_budget: Number(projectForm.approved_budget || 0),
      estimated_cost: Number(projectForm.estimated_cost || 0),
      completion_percent: Number(projectForm.completion_percent || 0),
      currency: projectForm.currency
        ? projectForm.currency.toUpperCase() : "",
    });
    payload.cost_center_ids = projectForm.cost_center_ids;
    if (editingProject) {
      delete payload.status;
      // Explicit nulls so optional fields can be cleared on edit.
      for (const key of ["description", "manager_user_id",
        "customer_id", "client_name", "start_date", "end_date",
        "actual_start_date", "actual_end_date", "tender_reference",
        "project_type", "category", "location"]) {
        if (!(key in payload)) payload[key] = null;
      }
      for (const key of Object.keys(payload)) {
        if (!["project_code", "name", "description",
          "manager_user_id", "customer_id", "client_name",
          "start_date", "end_date", "actual_start_date",
          "actual_end_date", "contract_value", "approved_budget",
          "estimated_cost", "currency", "completion_percent",
          "tender_reference", "project_type", "category",
          "location", "cost_center_ids"].includes(key)) {
          delete payload[key];
        }
      }
    }
    const result = await action.run(() => (editingProject
      ? updateProject(company.id, editingProject.id, payload)
      : createProject(company.id, payload)));
    if (result) {
      setProjectForm(null);
      setEditingProject(null);
      if (result.id) openProject(result.id);
      else setView("directory");
    }
  }

  const projectColumns = (rowsAreDashboard) => [
    { key: "project_code", label: t.code },
    { key: "name", label: t.name },
    { key: "status", label: t.status,
      render: (row) => <StatusBadge t={t} value={row.status} /> },
    { key: "client_name", label: t.clientName },
    { key: "location", label: t.location },
    { key: "start_date", label: t.startDate,
      render: (row) => fmtDate(row.start_date) },
    { key: "end_date", label: t.endDate,
      render: (row) => fmtDate(row.end_date) },
    ...(rowsAreDashboard && financial ? [
      { key: "contract_value", label: t.contractValue,
        render: (row) => fmtMoney(row.contract_value, row.currency) },
      { key: "approved_budget", label: t.approvedBudget,
        render: (row) => fmtMoney(row.approved_budget, row.currency) },
      { key: "committed", label: t.committed,
        render: (row) => fmtMoney(row.committed, row.currency) },
      { key: "actual", label: t.actual,
        render: (row) => fmtMoney(row.actual, row.currency) },
      { key: "remaining_budget", label: t.remaining,
        render: (row) => (
          <span style={{ color: row.over_budget ? "#b3261e" : undefined }}>
            {fmtMoney(row.remaining_budget, row.currency)}
          </span>) },
      { key: "forecast_at_completion", label: t.forecast,
        render: (row) => fmtMoney(
          row.forecast_at_completion, row.currency) },
      { key: "alerts", label: t.alerts, sortable: false,
        render: (row) => (row.alerts || [])
          .map((alert) => enumLabel(t, "alert", alert)).join(", ")
          || "—" },
    ] : []),
    { key: "completion_percent", label: t.completion,
      render: (row) => (
        <span style={{ display: "grid", gap: 2 }}>
          <Bar percent={row.completion_percent} />
          <span>{row.completion_percent}%</span>
        </span>) },
    { key: "actions", label: t.actions, sortable: false,
      render: (row) => (
        <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          <button type="button" onClick={() => openProject(row.id)}>
            {t.details}
          </button>
          {canManage && !isProjectReadOnly(row.status) && (
            <button type="button" onClick={() => {
              const full = directory.find((entry) => entry.id === row.id);
              startEdit(full || row);
            }}>{t.edit}</button>
          )}
        </span>
      ) },
  ];

  const topTabs = [
    { id: "dashboard", label: t.dashboard },
    { id: "directory", label: t.directory },
    { id: "inbox", label: t.approvalInbox },
    ...(hasRole(POLICY_READ_ROLES, userRole)
      ? [{ id: "policies", label: t.approvalPolicies }] : []),
    ...(financial ? [{ id: "reports", label: t.reports }] : []),
    { id: "costCenters", label: t.costCenters },
  ];
  const detailTabs = [
    { id: "overview", label: t.overview },
    { id: "team", label: t.team },
    { id: "plan", label: t.plan },
    ...(financial ? [{ id: "budget", label: t.budget }] : []),
    { id: "materialRequests", label: t.materialRequests },
    { id: "procurement", label: t.procurement },
    { id: "materials", label: t.materials },
    ...(financial ? [
      { id: "expenses", label: t.expenses },
      { id: "labor", label: t.labor },
      { id: "financials", label: t.financials },
    ] : []),
    { id: "activity", label: t.activity },
    { id: "documents", label: t.documentsNotes },
  ];

  return (
    <section style={{ display: "grid", gap: 16, padding: 16 }}>
      <header>
        <h2 style={{ margin: 0 }}>{t.title}</h2>
        <p style={{ margin: "4px 0 0" }}>{t.subtitle}</p>
        {isScopedRole(userRole) && (
          <p style={{ margin: "4px 0 0", opacity: 0.8 }}>{t.scopedNote}</p>
        )}
        {!financial && (
          <p style={{ margin: "4px 0 0", opacity: 0.8 }}>
            {t.financialsRestricted}
          </p>
        )}
        {state.data?.dashboard?.profit_restricted && financial && (
          <p style={{ margin: "4px 0 0", opacity: 0.8 }}>
            {t.profitRestricted}
          </p>
        )}
      </header>
      <Notices t={t} loading={state.loading}
        error={state.error || action.error} success={action.success} />
      <div style={formStyle}>
        <Tabs tabs={topTabs}
          active={view === "detail" || view === "form" ? "" : view}
          onChange={(id) => { setView(id); setSelectedId(null); }} />
        <SelectField label={t.status} value={statusFilter}
          onChange={setStatusFilter} emptyLabel={t.all}
          options={PROJECT_STATUSES.map((status) => ({
            value: status, label: enumLabel(t, "st", status),
          }))} />
        {canCreate && view !== "form" && (
          <button type="button" onClick={() => {
            setEditingProject(null);
            setProjectForm(emptyProject());
            setView("form");
          }}>{t.createProject}</button>
        )}
        <button type="button" onClick={state.refresh}>{t.refresh}</button>
      </div>

      {view === "dashboard" && (
        <div style={{ display: "grid", gap: 12 }}>
          {portfolio && (
            <>
              <h3 style={{ margin: 0 }}>{t.totalsByCurrency}</h3>
              <SortableTable t={t} rows={portfolio.totals_by_currency || []}
                rowKey={(row) => row.currency} searchKeys={["currency"]}
                columns={[
                  { key: "currency", label: t.currency },
                  { key: "projects", label: t.projectsCount },
                  { key: "contract_value", label: t.contractValue,
                    render: (row) => fmtMoney(
                      row.contract_value, row.currency) },
                  { key: "approved_budget", label: t.approvedBudget,
                    render: (row) => fmtMoney(
                      row.approved_budget, row.currency) },
                  { key: "actual", label: t.actual,
                    render: (row) => fmtMoney(row.actual, row.currency) },
                  { key: "committed_remaining",
                    label: t.committedRemaining,
                    render: (row) => fmtMoney(
                      row.committed_remaining, row.currency) },
                  { key: "forecast_at_completion", label: t.forecast,
                    render: (row) => fmtMoney(
                      row.forecast_at_completion, row.currency) },
                  { key: "outstanding", label: t.outstanding,
                    render: (row) => fmtMoney(
                      row.outstanding, row.currency) },
                  { key: "paid_total", label: t.paid,
                    render: (row) => fmtMoney(
                      row.paid_total, row.currency) },
                ]} />
              <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
                {Object.entries(portfolio.count_by_status || {})
                  .map(([status, count]) => (
                    <Metric key={status}
                      label={enumLabel(t, "st", status)} value={count} />
                  ))}
              </div>
              {(portfolio.over_budget_projects || []).length > 0 && (
                <div role="alert" style={{ color: "#b3261e" }}>
                  {t.overBudget}: {portfolio.over_budget_projects
                    .map((row) => row.project_code).join(", ")}
                </div>
              )}
              <h3 style={{ margin: 0 }}>{t.upcomingMilestones}</h3>
              <SortableTable t={t}
                rows={portfolio.upcoming_milestones || []}
                searchKeys={["name"]}
                columns={[
                  { key: "name", label: t.milestone },
                  { key: "due_date", label: t.dueDate,
                    render: (row) => fmtDate(row.due_date) },
                  { key: "overdue", label: t.overdue,
                    render: (row) => (row.overdue ? t.yes : t.no) },
                  { key: "progress_percent", label: t.progress,
                    render: (row) => `${row.progress_percent}%` },
                  { key: "actions", label: t.actions, sortable: false,
                    render: (row) => (
                      <button type="button"
                        onClick={() => openProject(row.project_id, "plan")}>
                        {t.details}
                      </button>) },
                ]} />
            </>
          )}
          <SortableTable t={t} rows={dashboardRows}
            columns={projectColumns(true)}
            searchKeys={["project_code", "name", "client_name",
              "location", "status"]} />
        </div>
      )}

      {view === "directory" && (
        <div style={{ display: "grid", gap: 12 }}>
          {state.data?.assignments && (
            <p style={{ margin: 0 }}>{t.myAssignments}: {
              Array.isArray(state.data.assignments)
                ? state.data.assignments.length
                : (state.data.assignments.assignments || []).length}
            </p>
          )}
          <SortableTable t={t} rows={directory}
            columns={projectColumns(false)}
            searchKeys={["project_code", "name", "client_name",
              "location", "project_type", "category", "status"]} />
        </div>
      )}

      {view === "form" && projectForm && (
        <form onSubmit={submitProject} style={cardStyle}>
          <h3 style={{ margin: 0 }}>
            {editingProject ? t.editProject : t.createProject}
          </h3>
          {!editingProject && <p style={{ margin: 0 }}>{t.autoCode}</p>}
          <div style={formStyle}>
            <Field label={t.code}>
              <input value={projectForm.project_code}
                onChange={(e) => setProjectForm(
                  { ...projectForm, project_code: e.target.value })} />
            </Field>
            <Field label={t.name}>
              <input required value={projectForm.name}
                onChange={(e) => setProjectForm(
                  { ...projectForm, name: e.target.value })} />
            </Field>
            <Field label={t.description}>
              <input value={projectForm.description}
                onChange={(e) => setProjectForm(
                  { ...projectForm, description: e.target.value })} />
            </Field>
            {state.data?.membersAvailable ? (
              <SelectField label={t.manager}
                value={members.find((member) => String(member.user_id)
                  === String(projectForm.manager_user_id))
                  ?.membership_id || ""}
                onChange={(membershipId) => {
                  const member = members.find(
                    (row) => row.membership_id === membershipId);
                  setProjectForm({
                    ...projectForm,
                    manager_user_id: member ? member.user_id : "",
                  });
                }}
                options={memberOptions(members)} emptyLabel={t.choose} />
            ) : (
              <Field label={`${t.manager} (user ID)`}>
                <input type="number" value={projectForm.manager_user_id}
                  onChange={(e) => setProjectForm(
                    { ...projectForm, manager_user_id: e.target.value })} />
              </Field>
            )}
            <SelectField label={t.customer} value={projectForm.customer_id}
              onChange={(value) => setProjectForm(
                { ...projectForm, customer_id: value })}
              options={namedOptions(customers,
                (row) => row.name || row.customer_name || row.id)}
              emptyLabel={t.choose} />
            <Field label={t.clientName}>
              <input value={projectForm.client_name}
                onChange={(e) => setProjectForm(
                  { ...projectForm, client_name: e.target.value })} />
            </Field>
            {!editingProject && (
              <SelectField label={t.status} includeEmpty={false}
                value={projectForm.status}
                onChange={(value) => setProjectForm(
                  { ...projectForm, status: value })}
                options={PROJECT_STATUSES
                  .filter((status) => !["completed", "cancelled",
                    "archived"].includes(status))
                  .map((status) => ({
                    value: status, label: enumLabel(t, "st", status),
                  }))} />
            )}
            <Field label={t.projectType}>
              <input value={projectForm.project_type}
                onChange={(e) => setProjectForm(
                  { ...projectForm, project_type: e.target.value })} />
            </Field>
            <Field label={t.category}>
              <input value={projectForm.category}
                onChange={(e) => setProjectForm(
                  { ...projectForm, category: e.target.value })} />
            </Field>
            <Field label={t.location}>
              <input value={projectForm.location}
                onChange={(e) => setProjectForm(
                  { ...projectForm, location: e.target.value })} />
            </Field>
            <Field label={t.tenderRef}>
              <input value={projectForm.tender_reference}
                onChange={(e) => setProjectForm(
                  { ...projectForm, tender_reference: e.target.value })} />
            </Field>
            <Field label={t.startDate}>
              <input type="date" value={projectForm.start_date}
                onChange={(e) => setProjectForm(
                  { ...projectForm, start_date: e.target.value })} />
            </Field>
            <Field label={t.endDate}>
              <input type="date" value={projectForm.end_date}
                onChange={(e) => setProjectForm(
                  { ...projectForm, end_date: e.target.value })} />
            </Field>
            <Field label={t.actualStart}>
              <input type="date" value={projectForm.actual_start_date}
                onChange={(e) => setProjectForm(
                  { ...projectForm, actual_start_date: e.target.value })} />
            </Field>
            <Field label={t.actualEnd}>
              <input type="date" value={projectForm.actual_end_date}
                onChange={(e) => setProjectForm(
                  { ...projectForm, actual_end_date: e.target.value })} />
            </Field>
            <Field label={t.contractValue}>
              <input type="number" min="0" step="any"
                value={projectForm.contract_value ?? "0"}
                onChange={(e) => setProjectForm(
                  { ...projectForm, contract_value: e.target.value })} />
            </Field>
            <Field label={t.approvedBudget}>
              <input type="number" min="0" step="any"
                value={projectForm.approved_budget ?? "0"}
                onChange={(e) => setProjectForm(
                  { ...projectForm, approved_budget: e.target.value })} />
            </Field>
            <Field label={t.estimatedCost}>
              <input type="number" min="0" step="any"
                value={projectForm.estimated_cost ?? "0"}
                onChange={(e) => setProjectForm(
                  { ...projectForm, estimated_cost: e.target.value })} />
            </Field>
            <Field label={t.currency}>
              <input maxLength={3} value={projectForm.currency}
                onChange={(e) => setProjectForm(
                  { ...projectForm,
                    currency: e.target.value.toUpperCase() })} />
            </Field>
            <Field label={t.completion}>
              <input type="number" min="0" max="100" step="any"
                value={projectForm.completion_percent}
                onChange={(e) => setProjectForm(
                  { ...projectForm,
                    completion_percent: e.target.value })} />
            </Field>
            <Field label={t.costCenterLinks}>
              <select multiple size={Math.min(5, Math.max(2, centers.length))}
                value={projectForm.cost_center_ids}
                onChange={(e) => setProjectForm({
                  ...projectForm,
                  cost_center_ids: [...e.target.selectedOptions]
                    .map((option) => option.value),
                })}>
                {centers.map((center) => (
                  <option key={center.id} value={center.id}>
                    {center.code} — {center.name}
                  </option>
                ))}
              </select>
            </Field>
            <button type="submit" disabled={action.busy}>{t.save}</button>
            <button type="button" onClick={() => {
              setProjectForm(null); setEditingProject(null);
              setView("directory");
            }}>{t.cancel}</button>
          </div>
        </form>
      )}

      {view === "detail" && (
        <div style={{ display: "grid", gap: 12 }}>
          <Notices t={t} loading={detailState.loading}
            error={detailState.error || detailAction.error}
            success={detailAction.success} />
          {detail && (
            <>
              <div style={formStyle}>
                <button type="button" onClick={() => {
                  setView("directory"); setSelectedId(null);
                }}>{t.back}</button>
                <h3 style={{ margin: 0 }}>
                  {detail.project_code} — {detail.name}{" "}
                  <StatusBadge t={t} value={detail.status} />
                </h3>
                {canManage && !isProjectReadOnly(detail.status) && (
                  <button type="button"
                    onClick={() => startEdit(detail)}>{t.edit}</button>
                )}
                {hasRole(PROJECT_DELETE_ROLES, userRole) && (
                  <button type="button" disabled={detailAction.busy}
                    onClick={() => setConfirm({ kind: "delete" })}>
                    {t.deleteProject}
                  </button>
                )}
              </div>
              <Tabs tabs={detailTabs} active={detailTab}
                onChange={setDetailTab} />
              {detailTab === "overview" && (
                <div style={{ display: "grid", gap: 12 }}>
                  <KeyValues entries={[
                    [t.description, detail.description],
                    [t.clientName, detail.client_name],
                    [t.location, detail.location],
                    [t.projectType, detail.project_type],
                    [t.category, detail.category],
                    [t.tenderRef, detail.tender_reference],
                    [t.currency, detail.currency],
                    [t.startDate, fmtDate(detail.start_date)],
                    [t.endDate, fmtDate(detail.end_date)],
                    [t.actualStart, fmtDate(detail.actual_start_date)],
                    [t.actualEnd, fmtDate(detail.actual_end_date)],
                    [t.completion, `${detail.completion_percent}%`],
                    [t.costCenterLinks, (detail.cost_centers || [])
                      .map((row) => `${row.code} — ${row.name}`)
                      .join(", ")],
                    ...(financial ? [
                      [t.contractValue, fmtMoney(
                        detail.contract_value, detail.currency)],
                      [t.approvedBudget, fmtMoney(
                        detail.approved_budget, detail.currency)],
                      [t.estimatedCost, fmtMoney(
                        detail.estimated_cost, detail.currency)],
                      [t.committed, fmtMoney(
                        detail.dashboard?.committed, detail.currency)],
                      [t.actual, fmtMoney(
                        detail.dashboard?.actual, detail.currency)],
                      [t.remaining, fmtMoney(
                        detail.dashboard?.remaining_budget,
                        detail.currency)],
                      [t.forecast, fmtMoney(
                        detail.dashboard?.forecast_at_completion,
                        detail.currency)],
                    ] : []),
                  ]} />
                  <Bar percent={detail.completion_percent} />
                  {canManage
                    && (detail.allowed_transitions || []).length > 0 && (
                    <div style={formStyle}>
                      <span>{t.transition}:</span>
                      {detail.allowed_transitions.map((status) => (
                        <button key={status} type="button"
                          disabled={detailAction.busy}
                          onClick={() => setConfirm(
                            { kind: "transition", status })}>
                          {enumLabel(t, "st", status)}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
              {detailTab === "team" && (
                <ProjectTeam company={company} t={t} userRole={userRole}
                  project={detail} members={members}
                  membersAvailable={state.data?.membersAvailable} />
              )}
              {detailTab === "plan" && (
                <ProjectPlan company={company} t={t} userRole={userRole}
                  project={detail} members={members}
                  membersAvailable={state.data?.membersAvailable} />
              )}
              {detailTab === "budget" && financial && (
                <ProjectBudget company={company} t={t} userRole={userRole}
                  project={detail} />
              )}
              {detailTab === "materialRequests" && (
                <ProjectMaterialRequests company={company} t={t}
                  userRole={userRole} project={detail} members={members}
                  membersAvailable={state.data?.membersAvailable}
                  suppliers={suppliers} />
              )}
              {detailTab === "procurement" && (
                <ProjectProcurement company={company} t={t}
                  userRole={userRole} project={detail}
                  suppliers={suppliers} canSeeFinancials={financial} />
              )}
              {detailTab === "materials" && (
                <ProjectMaterials company={company} t={t}
                  userRole={userRole} project={detail} />
              )}
              {detailTab === "expenses" && financial && (
                <ProjectExpenses company={company} t={t}
                  userRole={userRole} project={detail} members={members}
                  membersAvailable={state.data?.membersAvailable}
                  suppliers={suppliers} />
              )}
              {detailTab === "labor" && financial && (
                <ProjectLabor company={company} t={t} userRole={userRole}
                  project={detail} members={members}
                  membersAvailable={state.data?.membersAvailable} />
              )}
              {detailTab === "financials" && financial && (
                <ProjectFinancials company={company} t={t}
                  userRole={userRole} project={detail}
                  suppliers={suppliers} />
              )}
              {detailTab === "activity" && (
                <ProjectActivity company={company} t={t} project={detail} />
              )}
              {detailTab === "documents" && (
                <ProjectDocumentsNotes company={company} t={t}
                  userRole={userRole} project={detail} />
              )}
            </>
          )}
        </div>
      )}

      {view === "inbox" && (
        <ApprovalInbox company={company} t={t} userRole={userRole}
          suppliers={suppliers}
          onOpenProject={(projectId) => openProject(
            projectId, "materialRequests")} />
      )}
      {view === "policies" && (
        <ApprovalPolicies company={company} t={t} userRole={userRole}
          members={members}
          membersAvailable={state.data?.membersAvailable} />
      )}
      {view === "reports" && financial && (
        <ProjectReports company={company} t={t} userRole={userRole}
          suppliers={suppliers} />
      )}

      {view === "costCenters" && (
        <div style={{ display: "grid", gap: 12 }}>
          <SortableTable t={t} rows={centers}
            searchKeys={["code", "name"]}
            columns={[
              { key: "code", label: t.code },
              { key: "name", label: t.name },
              { key: "description", label: t.description },
              { key: "is_active", label: t.status,
                render: (row) => (row.is_active === false
                  ? t.inactive : t.active) },
              ...(hasRole(COST_CENTER_WRITE_ROLES, userRole) ? [{
                key: "actions", label: t.actions, sortable: false,
                render: (row) => (
                  <span style={{ display: "flex", gap: 6 }}>
                    <button type="button" disabled={action.busy}
                      onClick={() => {
                        setEditingCenter(row);
                        setCenterForm({
                          code: row.code, name: row.name,
                          description: row.description || "",
                        });
                      }}>{t.edit}</button>
                    {row.is_active !== false && (
                      <button type="button" disabled={action.busy}
                        onClick={() => action.run(() => updateCostCenter(
                          company.id, row.id, { is_active: false }))}>
                        {t.deactivate}
                      </button>
                    )}
                  </span>
                ),
              }] : []),
            ]} />
          {hasRole(COST_CENTER_WRITE_ROLES, userRole) && (
            <form style={formStyle} onSubmit={async (event) => {
              event.preventDefault();
              const result = await action.run(() => (editingCenter
                ? updateCostCenter(
                  company.id, editingCenter.id, cleanPayload(centerForm))
                : createCostCenter(company.id, cleanPayload(centerForm))));
              if (result) {
                setCenterForm({ code: "", name: "", description: "" });
                setEditingCenter(null);
              }
            }}>
              <Field label={t.code}>
                <input required value={centerForm.code}
                  onChange={(e) => setCenterForm(
                    { ...centerForm, code: e.target.value })} /></Field>
              <Field label={t.name}>
                <input required value={centerForm.name}
                  onChange={(e) => setCenterForm(
                    { ...centerForm, name: e.target.value })} /></Field>
              <Field label={t.description}>
                <input value={centerForm.description}
                  onChange={(e) => setCenterForm(
                    { ...centerForm, description: e.target.value })} />
              </Field>
              <button type="submit" disabled={action.busy}>
                {editingCenter ? t.save : t.addCostCenter}
              </button>
              {editingCenter && (
                <button type="button" onClick={() => {
                  setEditingCenter(null);
                  setCenterForm({ code: "", name: "", description: "" });
                }}>{t.cancel}</button>
              )}
            </form>
          )}
        </div>
      )}

      {confirm?.kind === "transition" && detail && (
        <ConfirmDialog t={t} busy={detailAction.busy}
          title={t.transition}
          message={`${detail.project_code}: `
            + `${enumLabel(t, "st", detail.status)} → `
            + enumLabel(t, "st", confirm.status)}
          confirmLabel={t.confirm}
          reasonLabel={t.transitionReason}
          reasonRequired={confirm.status === "cancelled"}
          onCancel={() => setConfirm(null)}
          onConfirm={async (reason) => {
            await detailAction.run(() => transitionProject(
              company.id, detail.id,
              cleanPayload({ to_status: confirm.status, reason })));
            setConfirm(null);
          }} />
      )}
      {confirm?.kind === "delete" && detail && (
        <ConfirmDialog t={t} busy={detailAction.busy}
          title={t.deleteProject} confirmLabel={t.delete}
          message={`${detail.project_code} — ${detail.name}`}
          onCancel={() => setConfirm(null)}
          onConfirm={async () => {
            const result = await detailAction.run(
              () => deleteProject(company.id, detail.id));
            setConfirm(null);
            if (result) { setSelectedId(null); setView("directory"); }
          }} />
      )}
    </section>
  );
}
