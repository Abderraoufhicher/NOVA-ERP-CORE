# NOVA ERP — Modular Workspace Design System

## Goal

Every current and future ERP module must render inside one coherent workspace. Adding Sales, Quality, Manufacturing, or Customer Service must add module content and navigation metadata—not a second visual shell or a separate design language.

## Current integration boundary

- The React workspace shell remains the single owner of the company header, navigation, responsive behavior, language direction, module content region, and floating-window host.
- Existing module components, APIs, data contracts, role checks, and workflows remain authoritative.
- The HTML file in `docs/design-previews/nova-erp-interface.html` is a visual reference only. It is not an operational module implementation and must never replace the React workspace.
- The shared primitives are scoped beneath `.nova-company` in `frontend/src/design-system/nova-workspace.css`. This prevents styling from leaking into authentication and public pages.

## Design foundations

The stylesheet defines shared semantic tokens for brand colors, surfaces, text, borders, status colors, spacing, radii, shadows, and focus rings. It also provides reusable classes:

| Purpose | Shared classes |
| --- | --- |
| Layout | `nova-ui-stack`, `nova-ui-inline`, `nova-ui-toolbar`, `nova-ui-grid` |
| Cards and metrics | `nova-ui-card`, `nova-ui-card--interactive`, `nova-ui-kpi`, `nova-ui-empty` |
| Actions and forms | `nova-ui-button`, `nova-ui-button--primary`, `nova-ui-field` |
| Data display | `nova-ui-table-wrap`, `nova-ui-table` |
| Status | `nova-ui-badge`, `nova-ui-badge--success`, `nova-ui-badge--warning`, `nova-ui-badge--danger` |

Use semantic tokens rather than hard-coded module-specific colors. Tables must remain horizontally accessible on narrow screens; controls must expose visible keyboard focus; reduced-motion preferences must be respected; layout must work in RTL and LTR.

## Module registration contract

The next integration phase should consolidate the current parallel module definitions (navigation sections, workspace groups, visibility rules, and the `renderSectionContent` switch) into one registry. Each module descriptor should contain:

- stable `id` and translation key;
- navigation group and icon;
- lazy-loaded React component;
- explicit visibility/role metadata for presentation only;
- optional mobile-navigation priority;
- optional capability/status metadata (available, planned, disabled).

The registry should drive the sidebar, mobile navigation, module launcher, page title, and component resolution. This removes duplicated registration and ensures a newly registered module inherits the shell and shared design system automatically.

**Security boundary:** client-side visibility is not authorization. Backend permissions and API enforcement remain authoritative. Never grant access merely because a module appears in the registry.

## Future modules

Register these as first-class modules when their functional implementation is ready:

1. Sales
2. Quality
3. Manufacturing
4. Customer Service

Do not create fake operational screens or imply that a planned module is implemented. A planned module may appear as unavailable/coming soon only when product requirements explicitly call for that state.

## Acceptance checklist for every module

- Uses the shared workspace content region; no independent sidebar/header.
- Uses shared tokens and primitives for cards, forms, buttons, tables, badges, and empty/loading/error states.
- Preserves company context and passes the selected company to its component.
- Uses the existing localization mechanism and supports RTL/LTR.
- Respects existing role and permission rules; server remains authoritative.
- Works at desktop, tablet, and mobile widths without clipped forms or inaccessible tables.
- Has keyboard-visible focus, semantic labels, and reduced-motion support.
- Does not change existing business logic, API behavior, data, or permissions as part of visual integration.

## Scope of this foundation change

This change adds the shared CSS foundation and its integration point. It does not yet refactor the current module registry or alter any existing module behavior. Registry consolidation and gradual migration of existing modules should be separate, reviewable changes with build and regression tests.
