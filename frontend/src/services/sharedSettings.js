import {
  getCompanyPaymentTerms,
  importCompanyPaymentTerms,
} from "./api";

export const paymentTermsStorageKey = (companyId) => `nova-payment-terms-v1-${companyId || "default"}`;

export async function loadSharedPaymentTerms(companyId) {
  if (!companyId) throw new Error("A company must be selected before loading payment terms.");
  const migrationKey = "nova_payment_terms_cloud_migrated_v1_" + String(companyId);
  if (localStorage.getItem(migrationKey) !== "1") {
    let migrationCompleted = true;
    let legacy = [];
    try {
      const value = JSON.parse(localStorage.getItem(paymentTermsStorageKey(companyId)) || "[]");
      legacy = Array.isArray(value) ? value : [];
    } catch {
      legacy = [];
    }
    if (legacy.length) {
      try {
        await importCompanyPaymentTerms(companyId, legacy.map((term) => ({
          id: term.id ? String(term.id).slice(0, 36) : undefined,
          name: String(term.name || term.code || "").trim(),
          code: String(term.code || "").trim() || null,
          description: String(term.description || "").trim() || null,
          is_active: term.is_active !== false,
        })).filter((term) => term.name));
      } catch (err) {
        // Read-only company members may still load the server payment terms.
        if (!String(err?.message || "").includes("HTTP 403")) throw err;
        migrationCompleted = false;
      }
    }
    if (migrationCompleted) localStorage.setItem(migrationKey, "1");
  }
  const rows = await getCompanyPaymentTerms(companyId);
  return Array.isArray(rows) ? rows.filter((term) => term.is_active !== false) : [];
}
