# NOVA Developer — ECC engineering methodology integration

Status: initial integration adapter (planning guidance only).

## Upstream

- Project: https://github.com/affaan-m/ECC
- License: MIT
- Reviewed source tree ref: `4adeee6732a12d1540f49a4d50a38ce8c97f9a53`
- Selected upstream practices: `python-patterns`, `backend-patterns`, `api-design`,
  `tdd-workflow`, `security-review`, and `verification-loop`.

This implementation is a compact, NOVA-specific adaptation of engineering practices.
It does not vendor the complete ECC repository, run ECC's hooks, install a third-party
agent runtime, or imply feature parity with Claude Code/Codex. The upstream project
documents different support levels by harness; NOVA uses ASI:One through its existing
bridge, so only portable workflow guidance is used here.

## Runtime behavior

`app/procurement/developer_ecc.py` supplies a small context bundle to the existing
ASI:One development planner. Only existing company module names and the requester's
authorized role are included. Employee, supplier, financial, customer, transaction,
credential, and other company records are not added by this adapter.

Each analyzed plan receives an `engineering_methodology` section containing:
- the source and reviewed upstream ref;
- the selected engineering skills;
- pending workflow phases (understand, plan, tests-first, implement, review, verify,
  owner approval);
- mandatory NOVA security guardrails;
- an explicit statement that execution is not enabled and no verification result is implied.

## Security and approval boundaries

- Company membership and role checks remain in the existing NOVA API.
- All work remains scoped to the selected company.
- The current declarative sandbox remains the only implementation mechanism.
- No model-generated source code, SQL, shell, migrations, Terraform, or arbitrary
  commands are executed.
- Company owner approval remains required before sandbox progression/publication.
- Production deployment, NOVA Core edits, infrastructure provisioning, and changes
  affecting other companies are not authorized by this integration.
- Secrets are never included in ASI context.

## Next stages (not enabled by this change)

1. Add an isolated, disposable code-worktree runner with strict resource and network limits.
2. Add allowlisted test/build actions and capture immutable evidence.
3. Add a diff review and security gate before company-owner approval.
4. Add a preview artifact and explicit publish approval.
5. Only then consider controlled company-specific source-code customization.

These stages require separate implementation and tests. This PR does not claim that
NOVA Developer can yet write or execute arbitrary software changes.

## Verification

Run the focused tests with the repository's existing test command:
`pytest -q tests/test_developer_ecc.py`

Then run the full backend, migration-safety, frontend, and self-hosted-container CI
checks. Deployment acceptance must be reported separately from CI results.
