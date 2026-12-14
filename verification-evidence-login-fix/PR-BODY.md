Title: Fix login connection: direct API origin, static-only Cloudflare Pages hosting

## Root cause
SPA routed all API calls through a Cloudflare Pages Function proxy
(/api on *.pages.dev), consuming Workers quota per request; quota
exhaustion broke login before reaching the API. Frontend had no
timeout/retry, so the spinner hung.

## Changes
- apiBaseUrl: direct API origin on every host; VITE_API_BASE_URL wins;
  VITE_SELF_HOSTED=true keeps relative origin. frontend/functions removed
  (static-only Pages deploy, zero Functions quota).
- api.js: 30s AbortController timeout, one wake-up retry for GET and
  login/MFA-verify, visible Arabic/English waking message.
- Backend CORS: Pages production + exact preview subdomains via
  CORS_ALLOWED_ORIGIN_REGEX, no wildcard with credentials.
- public/_redirects SPA fallback; docs/STATIC-HOSTING-AND-FREE-API.md
  (zero-cost API/DB options, launch + rollback).
- Tests: apiBaseUrl/api-timeout frontend tests, CORS backend tests.

## Verification (local, dummy data)
Backend full suite, frontend tests+build, disposable PostgreSQL to
cs20261213a, 2-company login/MFA/isolation E2E — see
verification-evidence-login-fix/.

## Base note
Branch is based on feat/backend-frontend-completion-20261213 (bbda0e6),
which shares no merge base with main; choose PR base accordingly.
No production change; do not merge/deploy without owner approval.
