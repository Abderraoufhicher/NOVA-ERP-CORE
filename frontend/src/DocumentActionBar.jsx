import { Download, Eye, Printer } from "lucide-react";

const labels = {
  ar: { view: "مشاهدة", download: "تحميل", print: "طباعة", choose: "اختر وثيقة من القائمة" },
  fr: { view: "Voir", download: "Télécharger", print: "Imprimer", choose: "Sélectionnez un document" },
  en: { view: "View", download: "Download", print: "Print", choose: "Select a document from the list" },
};

export default function DocumentActionBar({ language = "ar", selectedLabel = "", onView, onDownload, onPrint, disabled = false }) {
  const t = labels[language] || labels.ar;
  const unavailable = disabled || !selectedLabel;
  return <div className="nova-document-action-bar" role="toolbar" aria-label={t.choose} dir={language === "ar" ? "rtl" : "ltr"}>
    <span className="nova-document-action-label">{selectedLabel || t.choose}</span>
    <button type="button" className="view" onClick={onView} disabled={unavailable || !onView}><Eye size={14}/>{t.view}</button>
    <button type="button" className="download" onClick={onDownload} disabled={unavailable || !onDownload}><Download size={14}/>{t.download}</button>
    <button type="button" className="print" onClick={onPrint} disabled={unavailable || !onPrint}><Printer size={14}/>{t.print}</button>
    <style>{`
      .nova-document-action-bar{display:flex;align-items:center;gap:7px;flex-wrap:wrap;padding:8px 10px;margin:0 0 12px;border:1px solid var(--border-color,rgba(130,130,150,.24));border-radius:8px;background:var(--card-bg,rgba(120,120,140,.04))}
      .nova-document-action-label{flex:1;min-width:140px;font-size:11px;color:var(--muted,#888);overflow-wrap:anywhere}
      .nova-document-action-bar button{height:32px;padding:0 10px;border:0;border-radius:4px;display:inline-flex;align-items:center;justify-content:center;gap:6px;font:inherit;font-size:11px;font-weight:700;cursor:pointer;color:#fff}
      .nova-document-action-bar button.view{background:#3B82F6}.nova-document-action-bar button.download{background:#10B981}.nova-document-action-bar button.print{background:#6B7280}
      .nova-document-action-bar button:disabled{opacity:.42;cursor:not-allowed}
    `}</style>
  </div>;
}
