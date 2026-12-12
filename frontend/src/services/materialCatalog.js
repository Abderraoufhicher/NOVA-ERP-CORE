import {
  getMaterialCatalog,
  importMaterialCatalog,
} from "./api";

const BASE_UNITS = [
  "pcs", "kg", "g", "ton", "l", "ml", "m", "m2", "m3", "box",
  "pack", "roll", "set", "pair", "sheet", "drum", "bag", "carton",
  "hr", "day", "lot",
];

function readArray(key) {
  try {
    const value = JSON.parse(localStorage.getItem(key) || "[]");
    return Array.isArray(value) ? value : [];
  } catch {
    return [];
  }
}

/**
 * Import the current browser's legacy catalog once, then always return
 * the company-scoped server copy. Import is merge-only and idempotent:
 * stale browser data cannot overwrite newer server records.
 */
export async function loadSharedMaterialCatalog(companyId) {
  if (!companyId) throw new Error("A company must be selected before loading the material catalog.");

  const suffix = String(companyId);
  const migrationKey = "nova_material_catalog_cloud_migrated_v1_" + suffix;
  if (localStorage.getItem(migrationKey) !== "1") {
    let migrationCompleted = true;
    const items = readArray("nova_items_v1_" + suffix);
    const units = readArray("nova_items_v1_" + suffix + "_units");
    const categories = readArray("nova_material_categories_v1_" + suffix);
    if (items.length || units.length || categories.length) {
      try {
        await importMaterialCatalog(companyId, {
          items: items.map((item) => ({
            id: item.id ? String(item.id).slice(0, 36) : undefined,
            item_no: String(item.item_no || "").trim(),
            description: String(item.description || "").trim(),
            unit: String(item.unit || "pcs").trim(),
            material_category: String(item.material_category || item.category || "").trim() || null,
            is_active: item.is_active !== false,
          })).filter((item) => item.item_no && item.description && item.unit),
          units: [...new Set([...BASE_UNITS, ...units.map(String)])],
          categories: categories.map(String),
        });
      } catch (err) {
        // Read-only company members may still load the server catalog.
        if (!String(err?.message || "").includes("HTTP 403")) throw err;
        migrationCompleted = false;
      }
    }
    if (migrationCompleted) localStorage.setItem(migrationKey, "1");
  }

  const result = await getMaterialCatalog(companyId);
  return {
    items: Array.isArray(result?.items) ? result.items : [],
    categories: Array.isArray(result?.categories) ? result.categories : [],
    units: [...new Set([...BASE_UNITS, ...(Array.isArray(result?.units) ? result.units : [])])],
  };
}
