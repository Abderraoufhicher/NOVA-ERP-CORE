
import { useState } from "react";
import { getToken } from "./services/api";
import {
  History,
  ChevronDown,
  ChevronUp,
  RefreshCw,
} from "lucide-react";
import PurchaseOrderActions from "./PurchaseOrderActions";

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ||
  "https://nova-api-xpv0.onrender.com"
).replace(/\/+$/, "");

const translations = {
  ar: {
    title: "سجل العمليات",
    show: "عرض سجل العمليات",
    hide: "إخفاء السجل",
    loading: "جارٍ تحميل السجل...",
    empty: "لا توجد عمليات مسجلة لهذا الأمر.",
    error: "تعذر تحميل سجل العمليات.",
    refresh: "تحديث السجل",
    actor: "نفذ العملية",
    action: "العملية",
    reason: "السبب / الملاحظة",
    date: "التاريخ والوقت",
    before: "الحالة السابقة",
    after: "الحالة الجديدة",
    details: "تفاصيل التغيير",
    created: "إنشاء",
    issued: "إصدار",
    cancelled: "إلغاء",
    updated: "تعديل",
    unknown: "مستخدم غير معروف",
  },
  fr: {
    title: "Historique des opérations",
    show: "Afficher l'historique",
    hide: "Masquer l'historique",
    loading: "Chargement de l'historique...",
    empty: "Aucune opération enregistrée pour ce bon.",
    error: "Impossible de charger l'historique.",
    refresh: "Actualiser l'historique",
    actor: "Effectué par",
    action: "Opération",
    reason: "Motif / commentaire",
    date: "Date et heure",
    before: "État précédent",
    after: "Nouvel état",
    details: "Détails du changement",
    created: "Création",
    issued: "Émission",
    cancelled: "Annulation",
    updated: "Modification",
    unknown: "Utilisateur inconnu",
  },
  en: {
    title: "Activity history",
    show: "View activity history",
    hide: "Hide activity history",
    loading: "Loading activity history...",
    empty: "No activity has been recorded for this order.",
    error: "Could not load activity history.",
    refresh: "Refresh history",
    actor: "Performed by",
    action: "Action",
    reason: "Reason / comment",
    date: "Date and time",
    before: "Previous state",
    after: "New state",
    details: "Change details",
    created: "Created",
    issued: "Issued",
    cancelled: "Cancelled",
    updated: "Updated",
    unknown: "Unknown user",
  },
};

function actionLabel(action, t) {
  const value = String(action || "").toLowerCase();

  if (value.includes("creat")) return t.created;
  if (value.includes("issu")) return t.issued;
  if (value.includes("cancel")) return t.cancelled;
  if (value.includes("updat") || value.includes("amend")) {
    return t.updated;
  }

  return action || "—";
}

function dateText(value) {
  if (!value) return "—";

  const date = new Date(value);

  return Number.isNaN(date.getTime())
    ? "—"
    : date.toLocaleString();
}

function formatState(value) {
  if (value == null) return "—";

  if (typeof value === "string") return value;

  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

export default function PurchaseOrderAuditPanel({
  companyId,
  orderId,
  source = "rfq",
  language = "ar",
}) {
  const t = translations[language] || translations.ar;
  const rtl = language === "ar";

  const [open, setOpen] = useState(false);
  const [records, setRecords] = useState([]);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");

  async function loadAudit() {
    if (!companyId || !orderId) return;

    setLoading(true);
    setError("");

    const basePath =
      source === "manual"
        ? "manual-purchase-orders"
        : "purchase-orders";

    const path =
      `/procurement/companies/${encodeURIComponent(companyId)}` +
      `/${basePath}/${encodeURIComponent(orderId)}/audit`;

    const headers = {
      Accept: "application/json",
    };

    const token = getToken();

    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }

    try {
      const response = await fetch(`${API_BASE_URL}${path}`, {
        method: "GET",
        headers,
      });

      const contentType =
        response.headers.get("content-type") || "";

      let data = null;

      if (contentType.includes("application/json")) {
        data = await response.json();
      } else {
        data = await response.text();
      }

      if (!response.ok) {
        const detail =
          data && typeof data === "object"
            ? data.detail || data.message
            : data;

        throw new Error(
          typeof detail === "string" ? detail : t.error
        );
      }

      setRecords(Array.isArray(data) ? data : []);
      setLoaded(true);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }

  async function togglePanel() {
    const nextOpen = !open;
    setOpen(nextOpen);

    if (nextOpen && !loaded) {
      await loadAudit();
    }
  }

  return (
    <>
      <PurchaseOrderActions
        companyId={companyId}
        orderId={orderId}
        source={source}
        language={language}
      />

      <section
        className="nova-po-audit"
        dir={rtl ? "rtl" : "ltr"}
      >
        <style>{`
          .nova-po-audit {
            margin-top: 15px;
            border: 1px solid var(--border-color, rgba(130,130,150,.25));
            border-radius: 11px;
            overflow: hidden;
          }

          .nova-po-audit-toggle {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            width: 100%;
            padding: 12px 14px;
            border: 0;
            background: var(--card-bg, rgba(120,120,140,.05));
            color: inherit;
            font: inherit;
            font-size: 13px;
            font-weight: 750;
            cursor: pointer;
            text-align: start;
          }

          .nova-po-audit-toggle-label {
            display: inline-flex;
            align-items: center;
            gap: 8px;
          }

          .nova-po-audit-content {
            padding: 13px;
            border-top: 1px solid var(--border-color, rgba(130,130,150,.2));
          }

          .nova-po-audit-entry {
            position: relative;
            padding: 12px;
            margin-bottom: 10px;
            border: 1px solid var(--border-color, rgba(130,130,150,.2));
            border-radius: 9px;
            background: var(--card-bg, rgba(120,120,140,.025));
          }

          .nova-po-audit-entry:last-child {
            margin-bottom: 0;
          }

          .nova-po-audit-entry-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            flex-wrap: wrap;
            margin-bottom: 9px;
          }

          .nova-po-audit-action {
            display: inline-flex;
            padding: 4px 9px;
            border-radius: 20px;
            background: rgba(103,82,213,.14);
            font-size: 11px;
            font-weight: 800;
          }

          .nova-po-audit-date {
            font-size: 11px;
            opacity: .7;
          }

          .nova-po-audit-meta {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
            gap: 9px 14px;
            font-size: 12px;
            line-height: 1.6;
          }

          .nova-po-audit-meta strong {
            display: block;
            margin-bottom: 2px;
            opacity: .7;
            font-size: 11px;
          }

          .nova-po-audit-reason {
            margin-top: 10px;
            padding: 9px 11px;
            border-radius: 8px;
            background: rgba(120,120,140,.08);
            font-size: 12px;
            line-height: 1.7;
            white-space: pre-wrap;
            overflow-wrap: anywhere;
          }

          .nova-po-audit-details {
            margin-top: 10px;
            font-size: 12px;
          }

          .nova-po-audit-details summary {
            cursor: pointer;
            font-weight: 700;
          }

          .nova-po-audit-details pre {
            max-height: 260px;
            overflow: auto;
            padding: 10px;
            margin-top: 8px;
            border-radius: 8px;
            background: rgba(120,120,140,.08);
            font-size: 11px;
            white-space: pre-wrap;
            overflow-wrap: anywhere;
          }

          .nova-po-audit-refresh {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            margin-bottom: 12px;
            padding: 7px 10px;
            border: 1px solid var(--border-color, rgba(130,130,150,.3));
            border-radius: 8px;
            background: transparent;
            color: inherit;
            font: inherit;
            font-size: 11px;
            cursor: pointer;
          }

          .nova-po-audit-message {
            margin: 8px 0;
            font-size: 12px;
            line-height: 1.7;
            opacity: .8;
          }

          .nova-po-audit-error {
            color: #dc6868;
          }
        `}</style>

        <button
          type="button"
          className="nova-po-audit-toggle"
          onClick={togglePanel}
          aria-expanded={open}
        >
          <span className="nova-po-audit-toggle-label">
            <History size={16} />
            {open ? t.hide : t.show}
          </span>

          {open ? (
            <ChevronUp size={16} />
          ) : (
            <ChevronDown size={16} />
          )}
        </button>

        {open && (
          <div className="nova-po-audit-content">
            <button
              type="button"
              className="nova-po-audit-refresh"
              onClick={loadAudit}
              disabled={loading}
            >
              <RefreshCw size={13} />
              {t.refresh}
            </button>

            {loading && (
              <p className="nova-po-audit-message">
                {t.loading}
              </p>
            )}

            {error && (
              <p className="nova-po-audit-message nova-po-audit-error">
                {error}
              </p>
            )}

            {!loading && !error && records.length === 0 && (
              <p className="nova-po-audit-message">
                {t.empty}
              </p>
            )}

            {!loading && records.map((record) => (
              <article
                className="nova-po-audit-entry"
                key={record.id}
              >
                <div className="nova-po-audit-entry-head">
                  <span className="nova-po-audit-action">
                    {actionLabel(record.action, t)}
                  </span>

                  <span className="nova-po-audit-date">
                    {dateText(record.created_at)}
                  </span>
                </div>

                <div className="nova-po-audit-meta">
                  <div>
                    <strong>{t.actor}</strong>
                    {record.actor_name || t.unknown}
                  </div>

                  <div>
                    <strong>{t.action}</strong>
                    {record.action || "—"}
                  </div>
                </div>

                {record.reason && (
                  <div className="nova-po-audit-reason">
                    <strong>{t.reason}: </strong>
                    {record.reason}
                  </div>
                )}

                {(record.before_state || record.after_state) && (
                  <details className="nova-po-audit-details">
                    <summary>{t.details}</summary>

                    {record.before_state && (
                      <>
                        <strong>{t.before}</strong>
                        <pre>
                          {formatState(record.before_state)}
                        </pre>
                      </>
                    )}

                    {record.after_state && (
                      <>
                        <strong>{t.after}</strong>
                        <pre>
                          {formatState(record.after_state)}
                        </pre>
                      </>
                    )}
                  </details>
                )}
              </article>
            ))}
          </div>
        )}
      </section>
    </>
  );
}
