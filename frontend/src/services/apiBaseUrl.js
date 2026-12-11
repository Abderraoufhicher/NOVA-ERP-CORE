const DEFAULT_API_ORIGIN = "https://nova-api-xpv0.onrender.com";
const CLOUDFLARE_PAGES_HOST_SUFFIX = ".pages.dev";
const CLOUDFLARE_CUSTOM_DOMAINS = new Set(["nova-erp.io", "www.nova-erp.io"]);

export function resolveApiBaseUrl(hostname, env = {}) {
  const normalizedHostname = String(hostname || "")
    .trim()
    .toLowerCase()
    .replace(/\\.$/, "");
  const usesCloudflareProxy =
    normalizedHostname.endsWith(CLOUDFLARE_PAGES_HOST_SUFFIX) ||
    CLOUDFLARE_CUSTOM_DOMAINS.has(normalizedHostname);

  const baseUrl = usesCloudflareProxy
    ? "/api"
    : (env.VITE_API_BASE_URL ??
      (env.VITE_SELF_HOSTED === "true" ? "" : DEFAULT_API_ORIGIN));

  return String(baseUrl).replace(/\\/+$/, "");
}
