# Projects Module — Identity and Authorization Integration Audit

Status: repository inspection only; this document records verified integration constraints and does not claim that project functionality exists.

## Verified identity model

The current employee identity used by NOVA company workflows is a `CompanyMembership`, not a separate project-specific employee record.

- `CompanyMembership` is unique by `(company_id, user_id)` and also exposes the tenant-safe unique key `(company_id, id)`.
- It stores the NOVA user reference, company role, active flag, and membership creation timestamp.
- `app/procurement/members.py` resolves the employee identity from the existing `User` row and returns membership ID, user ID, email, full name, role, active state, and award permission.
- The existing member directory is guarded by `require_membership_manager`, currently allowing company_admin, company_admin_limited, and procurement_manager. Do not reuse that management endpoint as the project team assignment authorization policy.
- The existing member invitation flow only links an already registered and email-verified NOVA user to the company. Project assignment should select from active company memberships; it must not create duplicate User or CompanyMembership rows.

## Verified HR profile model

`app/procurement/hr_workflow.py` defines `EmployeeProfile` in `company_employee_profiles`.

- It has a unique `membership_id`, so each company membership can have at most one HR profile.
- It includes `company_id`, `membership_id`, `department`, `direct_manager_membership_id`, and annual leave balance.
- Composite foreign keys bind both the employee membership and direct manager membership to the same company.
- The HR employee directory returns active memberships and optionally enriches them with the HR profile and manager display name.
- The HR directory endpoint is restricted to company_admin and hr_manager.

Therefore, project membership should reference `CompanyMembership.id` with a composite `(company_id, membership_id)` foreign key. It may display HR department/profile data when available, but it must not require an HR profile: existing company members without one are still valid project team members.

## Project role design implications

Project roles are scoped to the project assignment, not the global company role. A user may be a procurement user globally and a project engineer on one project without changing their company membership role.

Suggested project assignment roles:
- `project_manager`
- `project_engineer`
- `site_supervisor`
- `project_member`
- `project_viewer`

Backend checks must combine:
1. authenticated NOVA user;
2. active company membership for the route's company;
3. active project assignment for the specific project;
4. project-assignment role and project lifecycle;
5. any existing procurement/accounting permission needed for the downstream action.

Do not infer project authority from a display label, department, direct-manager relationship, or company role alone. Project membership administration should be limited to company_admin and an explicitly assigned project_manager, with the latter restricted to their own project. A project engineer/site supervisor may create material requests only for projects where their assignment is active.

## Required implementation tests

- Reject a membership ID belonging to another company, even if the user ID is otherwise valid.
- Reject inactive company memberships and inactive project assignments for material request creation.
- Permit an active company member with no `EmployeeProfile` row to be assigned to a project.
- Ensure a project manager cannot assign members to a different project.
- Ensure changing a company role does not silently change the person's project assignment role.
- Ensure deactivating a company membership immediately blocks project actions without deleting historical project assignment or cost records.
- Verify project team list/detail APIs do not disclose members from another tenant.

## Scope boundary

This audit does not add database tables, migrations, API endpoints, or UI. The next implementation step remains the Project and ProjectMembership models plus company-scoped API and migration, followed by project-originated Purchase Request integration. The Projects module is not implemented until the full backend, frontend, accounting linkage, tests, and CI gates pass on one commit.
