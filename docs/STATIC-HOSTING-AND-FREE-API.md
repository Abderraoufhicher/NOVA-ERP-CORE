# NOVA ERP — Static hosting (zero Cloudflare quota) + free API/DB

## Root cause fixed
The SPA routed every API call through a Cloudflare Pages Function proxy
(`frontend/functions/api/[[path]].js`) because `resolveApiBaseUrl` returned
`/api` on `*.pages.dev`. Pages Functions consume Workers quota
(100k requests/day free); static assets are free/unlimited. When quota was
exhausted, login failed before reaching the API, and the frontend had no
timeout/retry, so the spinner hung.

Fix: the SPA now calls the API origin directly on every host
(`VITE_API_BASE_URL` build-time override, default the current API origin;
`VITE_SELF_HOSTED=true` for single-host reverse-proxy deployments). The
`frontend/functions/` directory is removed so a Pages deploy is static-only
and consumes no Functions quota. Requests time out after 30s (cold-start
tolerant) with a clear Arabic/English message; GET and login/MFA-verify get
one automatic wake-up retry with a visible "server is waking" toast.
Backend CORS allows the production Pages origin plus exact preview
subdomains via `CORS_ALLOWED_ORIGIN_REGEX`
(default `https://([a-z0-9-]+\.)?nova-erp-core\.pages\.dev`), never `*`
with credentials. `frontend/public/_redirects` provides SPA fallback;
`_headers` keeps security headers (CSP `connect-src https:` permits the
direct API origin).

## Cloudflare Pages (static only) launch
1. Build: `cd frontend && npm ci && VITE_API_BASE_URL=https://<api-origin> npm run build`
2. Deploy `frontend/dist` to Pages (dashboard upload or `wrangler pages deploy dist`).
   No `functions/` directory exists, so no Functions quota is consumed.
3. Verify: login, MFA, each nav section; browser Network shows calls going
   directly to the API origin, none to `/api/*` on pages.dev.
Rollback: redeploy the previous Pages deployment (one click) or point DNS
back; the API/DB are untouched by a frontend rollback.

## Free API + database options (zero cost, honest limits)
- **Recommended stable: Oracle Cloud Always Free VPS** — one ARM VM runs
  Caddy/Nginx (static SPA + TLS via Let's Encrypt) + FastAPI + PostgreSQL.
  No sleep. Limits: card required at signup, ARM capacity varies by region,
  idle-reclamation policy, you own updates/backups. Set
  `VITE_SELF_HOSTED=true` build, or serve SPA and API on subdomains.
- **Lightest: static SPA (Pages, no Functions) + Render Free API + Neon
  Free Postgres.** Render Free sleeps after ~15 min (first login ~1 min;
  the wake-up retry covers it), 750 h/month. Neon Free: 1 GB, scale-to-zero,
  fast wake, no 30-day deletion (unlike Render Free Postgres, which expires
  after 30 days — do not keep production data there).
- GitHub Pages can host the SPA but requires a public repo (source exposed)
  and its terms discourage commercial SaaS; not recommended.
- No free tier has an SLA; keep scheduled `pg_dump` backups off-host.

## Required environment variable names (values set in host panel only)
API: `DATABASE_URL`, `SECRET_KEY`, `NOVA_PLATFORM_OWNER_EMAIL`,
`CORS_ALLOWED_ORIGINS`, `CORS_ALLOWED_ORIGIN_REGEX`, `FRONTEND_BASE_URL`,
`NOVA_APP_DB_ROLE`, plus existing `.env.example` entries.
Frontend build: `VITE_API_BASE_URL` (or `VITE_SELF_HOSTED=true`).

## Launch checklist / rollback
Migrate DB (`alembic upgrade head`, head `cs20261213a`) on a restored
backup in staging first; run diagnostics pack (177 tenant tables); owner
login+MFA test; two-company isolation probe; then switch the SPA build's
`VITE_API_BASE_URL`. Rollback = previous Pages deployment + previous API
origin; never downgrade migrations after writes open — forward-fix.
