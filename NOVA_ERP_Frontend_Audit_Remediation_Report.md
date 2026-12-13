# NOVA ERP — Frontend Audit, UX/UI Optimization & Remediation — Report
Date: 2026-12-13 (UTC) · Branch: `audit/frontend-ux-remediation-20261213` (based on `feat/bank-fx-revaluation-implementation` @ b6ff217)
Repo: https://github.com/Abderraoufhicher/NOVA-ERP-CORE · Frontend: https://nova-erp-core.pages.dev · API: https://nova-api-xpv0.onrender.com
Isolation: all work on the audit branch only. No merge, no deploy, no production changes.

## Commits (3, logically grouped)
1. `88634b0` fix(layout): use full viewport width for the company workspace — CompanyWorkspace.jsx
2. `d03d516` refactor(header): remove company-name branding from the main workspace header — CompanyWorkspace.jsx
3. `f46e380` fix(ux): stop leaking HTTP status codes in user-facing errors — services/api.js

## 1. Complete inventory (frontend/)
- Stack: React 18.3.1 + Vite 6.0.7, no TypeScript, no router library — mode-based navigation in App.jsx. lucide-react icons. Custom CSS design system (8 files, ~6.4k lines): nova-redesign (2330), index (1072), nova-visual-refresh (814), nova-calm-ai (676), nova-operations-ui (471), workspace-polish (442), nova-core-ui (352), nova-mobile-entry-fix (266).
- src/: 61 entries, 26,342 lines JSX. Largest components: InventoryWorkspace 2710, CompanyWorkspace 1735, App 1677, AwardWorkspace 1297, PurchaseOrdersDirectory 1286, EmployeeManagement 1177, QuotationsWorkspace 1164, RFQWorkspace 1118, ManualPurchaseOrderForm 999, ProcurementWorkspace 902, InventoryOperations 824, PurchaseOrderActions 794, AccountsWorkspace 766, PurchaseOrdersWorkspace 694, InventoryAdjustment 584, InfrastructurePreferencesPanel 537, GeneralLedgerWorkspace 503, PurchaseOrderAuditPanel 476.
- Services: api.js 1227 (all API access through a shared request() with token handling, 401 session-expiry event, 503 wake-up message), inventory, awards, manualPurchaseOrders, employees, quotationApi, materialCatalog, sharedSettings, apiBaseUrl, registrationValidation.
- Screens: landing/login (+ company request, MFA challenge), user profile/preferences (language, theme, palette — persisted via GET/PUT /users/me/preferences), company workspace shell with sections routed by activeSection (dashboard, procurement, inventory, accounts/ledger, quotations, RFQs, purchase orders, awards, employees, copilot, company administration/settings), plus print/legal document generation (documentPrint.js, agentReportFormat.js).
- i18n: pattern `language === "ar" ? … : language === "fr" ? … : English` across 116 selectable languages; Arabic RTL default (html dir=rtl), French LTR verified live. Non-ar/fr languages fall back to English — documented limitation.

## 2. Defects found and FIXED (this branch)
- FIXED (High, UX/branding): the main workspace header displayed the selected company name as the H1 heading (branding position). Now shows the workspace title; company identity preserved in: company picker (now always visible when a company is selected), company settings/administration, invoices and legal documents, user account menu. Platform-owner header unchanged.
- FIXED (Medium, layout): `.nova-company` container was capped at `min(1500px, calc(100% - 48px))` — on >1548px screens the workspace wasted width. Now `width:100%; max-width:none` (nova-redesign.css already enforced this with !important; the base is now consistent and the redesign override stays harmless).
- FIXED (Medium, UX): user-facing error messages leaked HTTP status: "Unable to retrieve invoice file (HTTP 404)" and "(HTTP …)" suffix on cheque attachment downloads. Status is kept on error.status for logging; users see clean messages. (The "(HTTP 401)" seen on production login comes from an older deployed build; the current source's generic request()/login path already formats clean errors.)
- VERIFIED-ALREADY-FIXED: the known 390px landing overflow — reproduced NEITHER on production (scrollWidth 390 = clientWidth 390, zero overflowing elements) nor on this branch's build at 390/768/1280/1920px. The nova-mobile-entry-fix.css commit series already resolved it; production now passes too. No change needed.

## 3. Defects found, NOT fixed (documented; require decision or auth'd testing)
- Design-system debt: 8 overlapping CSS files with heavy `!important` layering (nova-redesign.css overrides nova-core-ui.css, itself overriding index.css). Consolidation is high-risk without visual regression tooling — deliberately not attempted.
- Workspace base font-size 12px (redesign 13px) — small for ERP data-dense tables; a global bump needs visual review across 40+ screens.
- Language selector offers 116 languages but only ar/fr/en have strings (rest silently fall back to English) — misleading choice list.
- CompanyWorkspace and App.jsx are 1,735/1,677-line monoliths — refactor candidates, out of scope for this pass.
- `window.alert` used once (PurchaseOrdersDirectory.jsx:397) for a destructive confirmation — should be a styled confirm dialog; low-risk but touches flow behavior, left for review.
- Security posture (from prior read-only audit, unchanged here): sourcemaps exposed, /docs & /openapi.json public, CSP report-only, CORS preflight 400 on direct API host. Backend-side; frontend branch cannot fix.
- Frontend permissions: no authorization weakening performed; UI gating unchanged. (Hiding UI is not treated as a security control; backend authorization untouched.)

## 4. Verification actually performed (commands + results)
- `npm run build` — PASS (vite 6.0.7, dist emitted; before and after the fixes).
- `npm test` (node --test: apiBaseUrl, registrationValidation, cloudflare-api-proxy) — 12/12 PASS after changes.
- Playwright (Chromium) on local preview of this branch: overflow probe at 390/768/1280/1920px — no horizontal overflow at any width; RTL Arabic default (dir=rtl, lang=ar, H1 "مرحباً بك في NOVA", login form present) and French LTR (dir=ltr, "Bienvenue sur NOVA") both render; email input present with correct type.
- Production comparison at 390px — no overflow (confirms known defect already resolved by deployed commits).
- Static sweeps: 0 TODO/FIXME, 0 console.log, 0 dangerouslySetInnerHTML/eval, icon-only buttons carry aria-labels.

## 5. Blocked / not tested (honest scope)
- All authenticated screens (workspaces, tables, dashboards, forms beyond login) could NOT be visually/functionally tested: no safe password entry channel was available this session (secure input prompt unavailable; password never requested/exposed). Their audit is code-level only. Header/layout/api changes were verified by build, tests, code review and unauthenticated smoke tests, not by logged-in screenshots.
- No lint/type-check exists in the project (no eslint/tsconfig) — nothing to run; reported as-is.
- Component-level automated tests (RTL/react-testing-library) not present — recommended for a future pass.

## 6. Files changed
- frontend/src/CompanyWorkspace.jsx — workspace heading (line ~1386), company-picker visibility (~1392), container width (~683-690)
- frontend/src/services/api.js — getAccountsInvoiceFile (~606), cheque attachment download (~723)

## 7. Readiness assessment
Production-safe, low-risk branch: 3 small, isolated, reviewable commits; build green; existing tests green; no behavioral/permission changes. To adopt: review the 3 commits and merge `audit/frontend-ux-remediation-20261213` into `feat/bank-fx-revaluation-implementation` at your discretion (not done, per constraints). Recommended follow-ups: CSS consolidation, authenticated visual regression pass (needs a QA login route), confirm-dialog for destructive ops, font-size review, language list trim to ar/fr/en until translations exist.
