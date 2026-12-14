# Login-fix local independent instance evidence (2026-12-14)
Disposable PostgreSQL (pgserver binaries, run as nobody), alembic upgrade
head = cs20261213a, FastAPI uvicorn 127.0.0.1:8000, dummy data only:
2 companies, company_admin each, platform owner user.
Results (e2e-results.json): health 200; CORS preflight from
https://nova-erp-core.pages.dev allowed; login both admins 200; /auth/me
200; cross-company probe 403; own company 200; 140 company-scoped GET
collection endpoints: 134x200, 5x422 (required query params), 1x403;
MFA self-setup 200, enable 200, login challenge issued, verify-login 200;
owner login 200. Frontend: npm test 30/30, vite build ok, dist has
_redirects+_headers and no functions/ directory (static-only).
No browser screenshot: no headless browser in this environment; UI
sections verified via build + endpoint sweep, not visual rendering.
Servers stopped after capture. Local only — not staging/production.
