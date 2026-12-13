import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  getLedgerAccounts, getLedgerPeriods, createLedgerPeriod, createLedgerAccount,
  getLedgerEntries, createLedgerEntry, postLedgerEntry,
  getLedgerTrialBalance, getLedgerProfitAndLoss, getLedgerBalanceSheet,
  closeLedgerPeriod, prepareLedgerYearEnd, finalizeLedgerYearEnd,
  deleteLedgerDraftEntry, reverseLedgerEntry, getLedgerAccountStatement,
  getPendingInventoryJournals, preparePendingInventoryJournals,
} from "./services/api";

const text = {
  ar: {
    title: "دفتر الأستاذ العام", subtitle: "المحاسبة بالقيد المزدوج ومتابعة أرصدة الحسابات", scopeNote:"تقييم المخزون بالمتوسط المرجح المتحرك. قيود حركات المخزون تُنشأ كمسودات، وفواتير الموردين المرتبطة بالاستلام تُسوّي GRNI وتُظهر فروقات الأسعار للمراجعة.",
    pendingItem:"الصنف", pendingWarehouse:"المستودع", pendingQuantity:"الكمية", pendingValue:"القيمة", pendingSourceCurrency:"عملة المصدر", pendingFxRate:"سعر الصرف المطبق", pendingInventoryTitle:"قيود تقييم مخزون تنتظر فترة مالية", pendingInventoryHelp:"اختر فترة مفتوحة تشمل تاريخ الحركة لتحضير قيود المخزون المعلقة كمسودات للمراجعة.", pendingInventoryEmpty:"لا توجد قيود مخزون معلقة.", pendingPrevious:"السابق", pendingNext:"التالي", preparePendingInventory:"تحضير القيود المعلقة", pendingOutsidePeriod:"حركات خارج الفترة المختارة",
    refresh: "تحديث", closePeriod: "إقفال الفترة", deleteDraft: "حذف المسودة", reverse: "إنشاء قيد عكسي", addAccount: "إضافة حساب", accountCode: "رمز الحساب", accountName: "اسم الحساب", accounts: "دليل الحسابات", periods: "الفترات المالية",
    trial: "ميزان المراجعة", profitLoss: "الأرباح والخسائر", balanceSheet: "الميزانية العمومية", journals: "القيود اليومية", newEntry: "قيد يومية جديد",
    date: "تاريخ القيد", period: "الفترة المالية", description: "البيان", entryCurrency:"عملة القيد", exchangeRate:"سعر الصرف (عملة الشركة لكل وحدة)",
    account: "الحساب", debit: "مدين", credit: "دائن", addLine: "إضافة سطر",
    remove: "حذف", saveDraft: "حفظ كمسودة", post: "ترحيل القيد",
    draft: "مسودة", posted: "مُرحّل", noEntries: "لا توجد قيود بعد",
    createPeriod: "إنشاء الفترة السنوية", noPeriods: "أنشئ فترة مالية قبل حفظ القيود",
    totalDebit: "إجمالي المدين", totalCredit: "إجمالي الدائن", balance: "الرصيد", openingBalance:"الرصيد الافتتاحي", periodDebit:"مدين الفترة", periodCredit:"دائن الفترة", closingBalance:"الرصيد الختامي", trialFrom:"من تاريخ", trialTo:"إلى تاريخ",
    code: "الرمز", name: "اسم الحساب", type: "النوع", currency: "عملة الشركة",
    successDraft: "تم حفظ القيد كمسودة. راجعه ثم رحّله.", successPost: "تم ترحيل القيد.",
    periodCreated: "تم إنشاء الفترة المالية.", yearEndTitle:"إقفال السنة المالية", yearStart:"بداية السنة", yearEnd:"نهاية السنة", yearPeriod:"فترة قيد الإقفال", prepareYearEnd:"تحضير قيد الإقفال", finalizeYearEnd:"اعتماد إقفال السنة", yearEndDraft:"مسودة الإقفال جاهزة. راجع القيد ورحّله قبل اعتماد الإقفال.", yearEndPosted:"قيد الإقفال مرحّل؛ يمكنك الآن إقفال فترات السنة.", yearEndDone:"تم إقفال الفترات المالية للسنة.", yearEndPending:"لا يوجد قيد إقفال لهذه السنة بعد.", loading: "جارٍ تحميل دفتر الأستاذ...",
    error: "تعذر تحميل دفتر الأستاذ.", types: {asset:"الأصول",liability:"الالتزامات",equity:"حقوق الملكية",revenue:"الإيرادات",expense:"المصروفات"},
  },
  en: {
    title: "General Ledger", subtitle: "Double-entry accounting and account balance tracking", scopeNote:"Inventory uses moving weighted-average costing. Stock movements create reviewable draft journals; supplier invoices for received stock clear GRNI and record purchase-price variance for review.",
    pendingItem:"Item", pendingWarehouse:"Warehouse", pendingQuantity:"Quantity", pendingValue:"Value", pendingSourceCurrency:"Source currency", pendingFxRate:"Applied FX rate", pendingInventoryTitle:"Inventory journals awaiting a fiscal period", pendingInventoryHelp:"Choose an open period containing the movement date to prepare pending inventory journals as drafts for review.", pendingInventoryEmpty:"No pending inventory journals.", pendingPrevious:"Previous", pendingNext:"Next", preparePendingInventory:"Prepare pending journals", pendingOutsidePeriod:"Movements outside selected period",
    refresh: "Refresh", closePeriod: "Close period", deleteDraft: "Delete draft", reverse: "Create reversal", addAccount: "Add account", accountCode: "Account code", accountName: "Account name", accounts: "Chart of accounts", periods: "Fiscal periods",
    trial: "Trial balance", profitLoss: "Profit & loss", balanceSheet: "Balance sheet", journals: "Journal entries", newEntry: "New journal entry",
    date: "Entry date", period: "Fiscal period", description: "Description", entryCurrency:"Entry currency", exchangeRate:"Exchange rate (base currency per 1 transaction-currency unit)",
    account: "Account", debit: "Debit", credit: "Credit", addLine: "Add line",
    remove: "Remove", saveDraft: "Save draft", post: "Post entry",
    draft: "Draft", posted: "Posted", noEntries: "No journal entries yet",
    createPeriod: "Create annual period", noPeriods: "Create a fiscal period before saving entries",
    totalDebit: "Total debit", totalCredit: "Total credit", balance: "Balance", openingBalance:"Opening balance", periodDebit:"Period debit", periodCredit:"Period credit", closingBalance:"Closing balance", trialFrom:"From date", trialTo:"To date",
    code: "Code", name: "Account name", type: "Type", currency: "Company currency",
    successDraft: "Draft saved. Review it before posting.", successPost: "Journal entry posted.",
    periodCreated: "Fiscal period created.", yearEndTitle:"Financial year-end close", yearStart:"Year start", yearEnd:"Year end", yearPeriod:"Period containing year-end", prepareYearEnd:"Prepare closing journal", finalizeYearEnd:"Finalize year close", yearEndDraft:"Closing journal prepared as a draft. Review and post it before finalizing.", yearEndPosted:"Closing journal is posted. You can now close the year's periods.", yearEndDone:"Fiscal periods for the year have been closed.", yearEndPending:"No closing journal exists for this year yet.", loading: "Loading general ledger...",
    error: "Could not load the general ledger.", types: {asset:"Assets",liability:"Liabilities",equity:"Equity",revenue:"Revenue",expense:"Expenses"},
  },
  fr: {
    title: "Grand livre général", subtitle: "Comptabilité en partie double et suivi des soldes", scopeNote:"Le stock utilise le coût moyen pondéré mobile. Les mouvements génèrent des brouillons comptables ; les factures des marchandises reçues soldent le GRNI et enregistrent les écarts de prix à vérifier.",
    pendingItem:"Article", pendingWarehouse:"Entrepôt", pendingQuantity:"Quantité", pendingValue:"Valeur", pendingSourceCurrency:"Devise source", pendingFxRate:"Taux appliqué", pendingInventoryTitle:"Écritures de stock en attente d’une période", pendingInventoryHelp:"Choisissez une période ouverte contenant la date du mouvement pour préparer les écritures en brouillon.", pendingInventoryEmpty:"Aucune écriture de stock en attente.", pendingPrevious:"Précédent", pendingNext:"Suivant", preparePendingInventory:"Préparer les écritures en attente", pendingOutsidePeriod:"Mouvements hors période sélectionnée",
    refresh: "Actualiser", closePeriod: "Clôturer la période", deleteDraft: "Supprimer le brouillon", reverse: "Créer une contrepassation", addAccount: "Ajouter un compte", accountCode: "Code du compte", accountName: "Nom du compte", accounts: "Plan comptable", periods: "Périodes fiscales",
    trial: "Balance générale", profitLoss: "Compte de résultat", balanceSheet: "Bilan", journals: "Écritures comptables", newEntry: "Nouvelle écriture",
    date: "Date", period: "Période fiscale", description: "Libellé", entryCurrency:"Devise de l’écriture", exchangeRate:"Taux (devise société par unité de devise de transaction)",
    account: "Compte", debit: "Débit", credit: "Crédit", addLine: "Ajouter une ligne",
    remove: "Supprimer", saveDraft: "Enregistrer le brouillon", post: "Comptabiliser",
    draft: "Brouillon", posted: "Comptabilisée", noEntries: "Aucune écriture",
    createPeriod: "Créer la période annuelle", noPeriods: "Créez une période avant d'enregistrer",
    totalDebit: "Total débit", totalCredit: "Total crédit", balance: "Solde", openingBalance:"Solde d’ouverture", periodDebit:"Débit de la période", periodCredit:"Crédit de la période", closingBalance:"Solde de clôture", trialFrom:"Date de début", trialTo:"Date de fin",
    code: "Code", name: "Nom du compte", type: "Type", currency: "Devise de l'entreprise",
    successDraft: "Brouillon enregistré. Vérifiez-le avant comptabilisation.", successPost: "Écriture comptabilisée.",
    periodCreated: "Période fiscale créée.", yearEndTitle:"Clôture de l’exercice", yearStart:"Début de l’exercice", yearEnd:"Fin de l’exercice", yearPeriod:"Période contenant la fin d’exercice", prepareYearEnd:"Préparer l’écriture de clôture", finalizeYearEnd:"Finaliser la clôture", yearEndDraft:"L’écriture de clôture est préparée en brouillon. Vérifiez-la et comptabilisez-la avant la finalisation.", yearEndPosted:"L’écriture de clôture est comptabilisée. Vous pouvez clôturer les périodes de l’exercice.", yearEndDone:"Les périodes fiscales de l’exercice sont clôturées.", yearEndPending:"Aucune écriture de clôture n’existe encore pour cet exercice.", loading: "Chargement du grand livre...",
    error: "Impossible de charger le grand livre.", types: {asset:"Actifs",liability:"Passifs",equity:"Capitaux propres",revenue:"Produits",expense:"Charges"},
  },
};

const today = () => new Date().toISOString().slice(0, 10);
const blankLine = () => ({ account_id: "", description: "", debit: "", credit: "" });
const money = (value, currency) => new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "USD", maximumFractionDigits: 2 }).format(Number(value || 0));

export default function GeneralLedgerWorkspace({ company, language = "ar", userRole = "viewer" }) {
  const t = text[language] || text.en;
  const rtl = ["ar", "fa", "ur"].includes(language);
  const canManageLedger = ["company_admin", "accounts_manager"].includes(userRole);
  const [accounts, setAccounts] = useState([]);
  const [periods, setPeriods] = useState([]);
  const [entries, setEntries] = useState([]);
  const [trial, setTrial] = useState(null);
  const [trialFromDate, setTrialFromDate] = useState(`${today().slice(0, 4)}-01-01`);
  const [trialToDate, setTrialToDate] = useState(today());
  const [profitLoss, setProfitLoss] = useState(null);
  const [balanceSheet, setBalanceSheet] = useState(null);
  const [accountStatement, setAccountStatement] = useState(null);
  const [entryDate, setEntryDate] = useState(today());
  const [entryCurrency, setEntryCurrency] = useState(String(company?.currency || "AED").toUpperCase());
  const [entryExchangeRate, setEntryExchangeRate] = useState("1");
  const [periodId, setPeriodId] = useState("");
  const [pendingPeriodId, setPendingPeriodId] = useState("");
  const [yearEndStart, setYearEndStart] = useState(`${today().slice(0,4)}-01-01`);
  const [yearEndDate, setYearEndDate] = useState(`${today().slice(0,4)}-12-31`);
  const [yearEndPeriodId, setYearEndPeriodId] = useState("");
  const [pendingInventoryJournals, setPendingInventoryJournals] = useState([]);
  const [pendingInventoryOffset, setPendingInventoryOffset] = useState(0);
  const pendingInventoryPageSize = 100;
  const [description, setDescription] = useState("");
  const [newAccount, setNewAccount] = useState({ code:"", name:"", account_type:"expense" });
  const [lines, setLines] = useState([blankLine(), blankLine()]);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const currency = String(company?.currency || "AED").toUpperCase();
  const totalDebit = useMemo(() => lines.reduce((sum, line) => sum + Number(line.debit || 0), 0), [lines]);
  const totalCredit = useMemo(() => lines.reduce((sum, line) => sum + Number(line.credit || 0), 0), [lines]);
  const balanced = totalDebit > 0 && Math.abs(totalDebit - totalCredit) < 0.00005;

  const load = useCallback(async () => {
    if (!company?.id) return;
    setLoading(true); setError("");
    try {
      const yearStart = `${today().slice(0, 4)}-01-01`;
      const [a, p, e, tb, pl, bs, pendingInventory] = await Promise.all([
        getLedgerAccounts(company.id), getLedgerPeriods(company.id),
        getLedgerEntries(company.id), getLedgerTrialBalance(company.id, trialFromDate, trialToDate),
        getLedgerProfitAndLoss(company.id, yearStart, today()),
        getLedgerBalanceSheet(company.id, today()),
        getPendingInventoryJournals(company.id, pendingInventoryPageSize, pendingInventoryOffset),
      ]);
      setAccounts(Array.isArray(a) ? a : []);
      setPeriods(Array.isArray(p) ? p : []);
      setEntries(Array.isArray(e) ? e : []);
      setTrial(tb);
      setProfitLoss(pl);
      setBalanceSheet(bs);
      setPendingInventoryJournals(Array.isArray(pendingInventory) ? pendingInventory : []);
      setPeriodId(current => {
        if (current && (p || []).some(x => x.id === current && x.status === "open")) return current;
        return (p || []).find(x => x.status === "open" && x.start_date <= today() && x.end_date >= today())?.id || "";
      });
      setPendingPeriodId(current => {
        if (current && (p || []).some(x => x.id === current && x.status === "open")) return current;
        return (p || []).find(x => x.status === "open")?.id || "";
      });
      setYearEndPeriodId(current => {
        if (current && (p || []).some(x => x.id === current && x.status === "open" && x.start_date <= yearEndDate && x.end_date >= yearEndDate)) return current;
        return (p || []).find(x => x.status === "open" && x.start_date <= yearEndDate && x.end_date >= yearEndDate)?.id || "";
      });
    } catch (e) { setError(e.message || t.error); }
    finally { setLoading(false); }
  }, [company?.id, t.error, yearEndDate, trialFromDate, trialToDate, pendingInventoryOffset]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { setEntryCurrency(currency); setEntryExchangeRate("1"); }, [company?.id, currency]);

  function updateLine(index, key, value) {
    setLines(current => current.map((line, i) => i === index ? {
      ...line, [key]: value,
      ...(key === "debit" && Number(value) > 0 ? { credit: "0" } : {}),
      ...(key === "credit" && Number(value) > 0 ? { debit: "0" } : {}),
    } : line));
  }

  async function addAccount(event) {
    event.preventDefault();
    if (!company?.id || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await createLedgerAccount(company.id, {
        ...newAccount,
        normal_balance: ["asset", "expense"].includes(newAccount.account_type) ? "debit" : "credit",
      });
      setNewAccount({ code:"", name:"", account_type:"expense" });
      await load();
    } catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function createAnnualPeriod() {
    if (!company?.id || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const year = Number(entryDate.slice(0, 4));
      const start = `${year}-01-01`;
      const end = `${year}-12-31`;
      const created = await createLedgerPeriod(company.id, { name: `FY ${year}`, start_date: start, end_date: end });
      setPeriodId(created.id);
      setNotice(t.periodCreated);
      await load();
      setPeriodId(created.id);
    } catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function saveDraft(event) {
    event.preventDefault();
    if (!company?.id || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await createLedgerEntry(company.id, {
        period_id: periodId, entry_date: entryDate, description,
        currency: entryCurrency.toUpperCase(), exchange_rate: entryExchangeRate,
        idempotency_key: `ui-${crypto.randomUUID()}`,
        lines: lines.map(line => ({
          account_id: line.account_id, description: line.description || description,
          debit: line.debit || "0", credit: line.credit || "0",
        })),
      });
      setNotice(t.successDraft);
      setDescription(""); setLines([blankLine(), blankLine()]);
      await load();
    } catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function openAccountStatement(accountId) {
    if (!company?.id) return;
    setError("");
    try {
      const result = await getLedgerAccountStatement(company.id, accountId);
      setAccountStatement(result);
    } catch (e) { setError(e.message || t.error); }
  }

  async function closePeriod(periodId) {
    if (!company?.id || busy) return;
    setBusy(true); setError(""); setNotice("");
    try { await closeLedgerPeriod(company.id, periodId); setNotice(t.closePeriod); await load(); }
    catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function prepareYearEnd() {
    if (!company?.id || busy || !yearEndPeriodId || !yearEndStart || !yearEndDate || yearEndDate < yearEndStart) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await prepareLedgerYearEnd(company.id, { start_date: yearEndStart, end_date: yearEndDate, period_id: yearEndPeriodId });
      setNotice(t.yearEndDraft);
      await load();
    } catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function finalizeYear() {
    if (!company?.id || busy || !yearEndPeriodId) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await finalizeLedgerYearEnd(company.id, { start_date: yearEndStart, end_date: yearEndDate, period_id: yearEndPeriodId });
      setNotice(t.yearEndDone);
      await load();
    } catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function deleteDraft(entryId) {
    if (!company?.id || busy) return;
    setBusy(true); setError(""); setNotice("");
    try { await deleteLedgerDraftEntry(company.id, entryId); await load(); }
    catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function reverseEntry(entryId) {
    if (!company?.id || busy) return;
    const reversalDate = today();
    const period = periods.find(p => p.status === "open" && p.start_date <= reversalDate && p.end_date >= reversalDate);
    if (!period) { setError(t.noPeriods); return; }
    setBusy(true); setError(""); setNotice("");
    try {
      await reverseLedgerEntry(company.id, entryId, {
        period_id: period.id, entry_date: reversalDate,
      });
      setNotice(t.successDraft);
      await load();
    } catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function preparePendingInventory() {
    if (!company?.id || busy || !pendingPeriodId) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await preparePendingInventoryJournals(company.id, pendingPeriodId);
      const outside = Number(result.pending_outside_selected_period || 0);
      setNotice(`${result.created_count || 0} · ${t.preparePendingInventory}${outside ? ` · ${outside} · ${t.pendingOutsidePeriod}` : ""}`);
      await load();
    } catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function postEntry(entryId) {
    if (!company?.id || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await postLedgerEntry(company.id, entryId);
      setNotice(t.successPost);
      await load();
    } catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  if (!company?.id) return null;
  const yearEndReference = `${yearEndStart}:${yearEndDate}`;
  const yearEndEntry = entries.find(entry => entry.reference_type === "year_end_close" && entry.reference_id === yearEndReference);

  return (
    <div className="nova-gl" dir={rtl ? "rtl" : "ltr"}>
      <style>{`
        .nova-gl{color:var(--text-primary,var(--text,inherit));display:grid;gap:16px}
        .nova-gl-head,.nova-gl-row,.nova-gl-actions{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
        .nova-gl h2{font-size:20px;margin:0 0 5px;font-weight:800}.nova-gl p{margin:0;color:var(--muted,#888);font-size:12px}
        .nova-gl-card{border:1px solid var(--border,rgba(130,130,150,.22));border-radius:13px;padding:16px;background:var(--surface,transparent);min-width:0}
        .nova-gl-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
        .nova-gl-kpis{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
        .nova-gl-kpi{padding:12px;border-radius:10px;background:var(--surface-2,rgba(120,120,140,.07))}
        .nova-gl-kpi strong{display:block;font-size:17px;margin-top:5px;font-variant-numeric:tabular-nums}
        .nova-gl label{display:grid;gap:6px;color:var(--muted,#888);font-size:11px;font-weight:700}
        .nova-gl input,.nova-gl select{min-width:0;width:100%;min-height:38px;padding:8px 10px;border:1px solid var(--border,rgba(130,130,150,.28));border-radius:8px;background:var(--surface,transparent);color:inherit;font:inherit;font-size:12px}
        .nova-gl button{border:1px solid var(--border,rgba(130,130,150,.3));border-radius:8px;padding:8px 12px;background:var(--surface-2,rgba(120,120,140,.08));color:inherit;font:inherit;font-size:12px;font-weight:700;cursor:pointer}
        .nova-gl button.primary{background:var(--accent,#7865dc);border-color:var(--accent,#7865dc);color:white}
        .nova-gl button:disabled{opacity:.5;cursor:not-allowed}
        .nova-gl-table{width:100%;border-collapse:collapse;font-size:12px}.nova-gl-table th,.nova-gl-table td{padding:9px 8px;border-bottom:1px solid var(--border,rgba(130,130,150,.15));text-align:start;white-space:nowrap}
        .nova-gl-table th{color:var(--muted,#888);font-size:10px}.nova-gl-scroll{overflow:auto}
        .nova-gl-line{display:grid;grid-template-columns:minmax(150px,1.2fr) minmax(100px,1fr) minmax(100px,.7fr) minmax(100px,.7fr) auto;gap:8px;align-items:end;margin:9px 0}
        .nova-gl-tag{font-size:10px;padding:4px 7px;border-radius:6px;background:var(--surface-2,rgba(120,120,140,.1))}
        .nova-gl-message{padding:10px 12px;border-radius:8px;background:color-mix(in srgb,var(--success,#239c70) 11%,var(--surface,white));color:var(--success,#239c70);font-size:12px}
        .nova-gl-error{padding:10px 12px;border-radius:8px;background:color-mix(in srgb,var(--danger,#d84b4b) 11%,var(--surface,white));color:var(--danger,#d84b4b);font-size:12px}
        @media(max-width:800px){.nova-gl-grid{grid-template-columns:1fr}.nova-gl-kpis{grid-template-columns:1fr}.nova-gl-line{grid-template-columns:1fr 1fr}.nova-gl-line label:first-child{grid-column:1/-1}}
      `}</style>

      <div className="nova-gl-head">
        <div><h2>{t.title}</h2><p>{t.subtitle} · {currency}</p></div>
        <button type="button" onClick={load} disabled={loading || busy}>{t.refresh}</button>
      </div>
      <div className="nova-gl-tag">{t.scopeNote}</div>
      {error && <div className="nova-gl-error" role="alert">{error}</div>}
      {notice && <div className="nova-gl-message" role="status">{notice}</div>}
      {loading ? <div className="nova-gl-card">{t.loading}</div> : <>
        <div className="nova-gl-kpis">
          <div className="nova-gl-kpi"><span>{t.totalDebit}</span><strong>{money(trial?.total_debit, currency)}</strong></div>
          <div className="nova-gl-kpi"><span>{t.totalCredit}</span><strong>{money(trial?.total_credit, currency)}</strong></div>
          <div className="nova-gl-kpi"><span>{t.periods}</span><strong>{periods.length}</strong></div>
        </div>

        <section className="nova-gl-card">
          <div className="nova-gl-row"><strong>{t.yearEndTitle}</strong><span className="nova-gl-tag">{yearEndEntry ? (yearEndEntry.status === "posted" ? t.posted : t.draft) : t.yearEndPending}</span></div>
          <div className="nova-gl-grid" style={{marginTop:12}}>
            <label>{t.yearStart}<input type="date" value={yearEndStart} onChange={e=>setYearEndStart(e.target.value)} /></label>
            <label>{t.yearEnd}<input type="date" value={yearEndDate} onChange={e=>{setYearEndDate(e.target.value);setYearEndPeriodId("");}} /></label>
            <label>{t.yearPeriod}<select value={yearEndPeriodId} onChange={e=>setYearEndPeriodId(e.target.value)}>
              <option value="">—</option>{periods.filter(p=>p.status==="open" && p.start_date <= yearEndDate && p.end_date >= yearEndDate).map(p=><option key={p.id} value={p.id}>{p.name} · {p.start_date} — {p.end_date}</option>)}
            </select></label>
          </div>
          <div className="nova-gl-actions" style={{marginTop:12}}>
            <button className="primary" type="button" onClick={prepareYearEnd} disabled={busy || !canManageLedger || !yearEndPeriodId || yearEndDate < yearEndStart}>{t.prepareYearEnd}</button>
            {yearEndEntry?.status === "posted" && <button type="button" onClick={finalizeYear} disabled={busy || !canManageLedger}>{t.finalizeYearEnd}</button>}
          </div>
          {yearEndEntry?.status === "posted" && <p style={{marginTop:10}}>{t.yearEndPosted}</p>}
        </section>

        <div className="nova-gl-grid">
          <section className="nova-gl-card">
            <div className="nova-gl-row"><strong>{t.accounts}</strong><span className="nova-gl-tag">{accounts.length}</span></div>
            {canManageLedger && <form onSubmit={addAccount} className="nova-gl-actions" style={{margin:"12px 0"}}>
              <input style={{maxWidth:120}} placeholder={t.accountCode} value={newAccount.code} onChange={e=>setNewAccount(v=>({...v,code:e.target.value}))} maxLength={32} required />
              <input style={{maxWidth:220}} placeholder={t.accountName} value={newAccount.name} onChange={e=>setNewAccount(v=>({...v,name:e.target.value}))} maxLength={160} required />
              <select style={{maxWidth:160}} value={newAccount.account_type} onChange={e=>setNewAccount(v=>({...v,account_type:e.target.value}))}>
                <option value="asset">{t.types.asset}</option><option value="liability">{t.types.liability}</option><option value="equity">{t.types.equity}</option><option value="revenue">{t.types.revenue}</option><option value="expense">{t.types.expense}</option>
              </select>
              <button type="submit" disabled={busy}>{t.addAccount}</button>
            </form>}
            <div className="nova-gl-scroll"><table className="nova-gl-table"><thead><tr><th>{t.code}</th><th>{t.name}</th><th>{t.type}</th></tr></thead>
              <tbody>{accounts.map(a=><tr key={a.id}><td>{a.code}</td><td>{a.name}</td><td>{t.types[a.account_type] || a.account_type}</td></tr>)}</tbody>
            </table></div>
          </section>
          <section className="nova-gl-card">
            <div className="nova-gl-row"><strong>{t.periods}</strong>{canManageLedger && <button type="button" onClick={createAnnualPeriod} disabled={busy}>{t.createPeriod}</button>}</div>
            <div className="nova-gl-scroll"><table className="nova-gl-table"><thead><tr><th>{t.name}</th><th>{t.date}</th><th>{t.period}</th><th></th></tr></thead>
              <tbody>{periods.map(p=><tr key={p.id}><td>{p.name}</td><td>{p.start_date} — {p.end_date}</td><td><span className="nova-gl-tag">{p.status}</span></td><td>{canManageLedger && p.status==="open" && <button type="button" onClick={()=>closePeriod(p.id)} disabled={busy}>{t.closePeriod}</button>}</td></tr>)}</tbody>
            </table></div>
          </section>
        </div>

        <section className="nova-gl-card">
          <div className="nova-gl-row">
            <strong>{t.pendingInventoryTitle}</strong>
            <span className="nova-gl-tag">{pendingInventoryJournals.length}</span>
          </div>
          <p style={{margin:"8px 0 12px"}}>{t.pendingInventoryHelp}</p>
          {pendingInventoryJournals.length ? <>
            <div className="nova-gl-scroll">
              <table className="nova-gl-table">
                <thead><tr><th>{t.date}</th><th>{t.pendingItem}</th><th>{t.pendingWarehouse}</th><th>{t.pendingQuantity}</th><th>{t.pendingSourceCurrency}</th><th>{t.pendingFxRate}</th><th>{t.pendingValue}</th></tr></thead>
                <tbody>{pendingInventoryJournals.map(row=><tr key={row.id}>
                  <td>{row.movement_date}</td>
                  <td>{row.sku} · {row.item_name}</td>
                  <td>{row.warehouse_name}<br/>{row.movement_type}</td>
                  <td>{row.quantity}</td>
                  <td>{row.source_currency || "—"}</td>
                  <td>{row.exchange_rate ? Number(row.exchange_rate).toLocaleString(undefined,{maximumFractionDigits:8}) : "—"}</td>
                  <td>{money(row.total_cost,row.currency)}</td>
                </tr>)}</tbody>
              </table>
            </div>
            <div className="nova-gl-actions" style={{marginTop:12}}>
              <button type="button" onClick={()=>setPendingInventoryOffset(value=>Math.max(0,value-pendingInventoryPageSize))} disabled={loading || pendingInventoryOffset===0}>{t.pendingPrevious}</button>
              <span className="nova-gl-tag">{pendingInventoryOffset+1}–{pendingInventoryOffset+pendingInventoryJournals.length}</span>
              <button type="button" onClick={()=>setPendingInventoryOffset(value=>value+pendingInventoryPageSize)} disabled={loading || pendingInventoryJournals.length<pendingInventoryPageSize}>{t.pendingNext}</button>
            </div>
            {canManageLedger && <div className="nova-gl-actions" style={{marginTop:12}}>
              <select value={pendingPeriodId} onChange={e=>setPendingPeriodId(e.target.value)}>
                <option value="">—</option>{periods.filter(p=>p.status==="open").map(p=><option key={p.id} value={p.id}>{p.name} · {p.start_date} — {p.end_date}</option>)}
              </select>
              <button className="primary" type="button" onClick={preparePendingInventory} disabled={busy || !pendingPeriodId}>{t.preparePendingInventory}</button>
            </div>}
          </> : <div className="nova-gl-tag">{t.pendingInventoryEmpty}</div>}
        </section>

        <div className="nova-gl-grid">
          <section className="nova-gl-card">
            <strong>{t.profitLoss}</strong>
            <div className="nova-gl-kpis" style={{marginTop:12}}>
              <div className="nova-gl-kpi"><span>{t.types.revenue}</span><strong>{money(profitLoss?.revenue,currency)}</strong></div>
              <div className="nova-gl-kpi"><span>{t.types.expense}</span><strong>{money(profitLoss?.expenses,currency)}</strong></div>
              <div className="nova-gl-kpi"><span>{t.balance}</span><strong>{money(profitLoss?.net_profit,currency)}</strong></div>
            </div>
          </section>
          <section className="nova-gl-card">
            <strong>{t.balanceSheet}</strong>
            <div className="nova-gl-kpis" style={{marginTop:12}}>
              <div className="nova-gl-kpi"><span>{t.types.asset}</span><strong>{money(balanceSheet?.assets,currency)}</strong></div>
              <div className="nova-gl-kpi"><span>{t.types.liability}</span><strong>{money(balanceSheet?.liabilities,currency)}</strong></div>
              <div className="nova-gl-kpi"><span>{t.types.equity}</span><strong>{money(balanceSheet?.equity,currency)}</strong></div>
            </div>
            {balanceSheet && Math.abs(Number(balanceSheet.balance_difference || 0)) > 0.0001 &&
              <div className="nova-gl-error" style={{marginTop:10}}>{t.balance}: {money(balanceSheet.balance_difference,currency)}</div>}
          </section>
        </div>

        <section className="nova-gl-card">
          <div className="nova-gl-row"><strong>{t.trial}</strong><div className="nova-gl-actions"><label>{t.trialFrom}<input type="date" value={trialFromDate} onChange={e=>setTrialFromDate(e.target.value)} /></label><label>{t.trialTo}<input type="date" value={trialToDate} onChange={e=>setTrialToDate(e.target.value)} /></label></div></div>
          {trial && <div className="nova-gl-kpis" style={{marginTop:12}}>
            {[
              ["opening", trial.opening_balanced, trial.opening_difference],
              ["period", trial.period_balanced, trial.period_difference],
              ["closing", trial.closing_balanced, trial.closing_difference],
            ].map(([kind, balanced, difference]) => <div key={kind} className={balanced ? "nova-gl-message" : "nova-gl-error"}>
              {language === "ar"
                ? `${kind === "opening" ? "الافتتاحي" : kind === "period" ? "حركة الفترة" : "الختامي"}: ${balanced ? "متوازن" : "غير متوازن"} · الفرق ${money(difference,currency)}`
                : language === "fr"
                  ? `${kind === "opening" ? "Ouverture" : kind === "period" ? "Mouvement période" : "Clôture"} : ${balanced ? "Équilibrée" : "Déséquilibrée"} · écart ${money(difference,currency)}`
                  : `${kind === "opening" ? "Opening" : kind === "period" ? "Period movement" : "Closing"}: ${balanced ? "Balanced" : "Out of balance"} · difference ${money(difference,currency)}`}
            </div>)}
          </div>}
          <div className="nova-gl-scroll"><table className="nova-gl-table"><thead><tr><th>{t.code}</th><th>{t.account}</th><th>{t.openingBalance}</th><th>{t.periodDebit}</th><th>{t.periodCredit}</th><th>{t.closingBalance}</th></tr></thead>
            <tbody>{(trial?.rows || []).map(row=><tr key={row.account_id}><td>{row.code}</td><td><button type="button" onClick={()=>openAccountStatement(row.account_id)}>{row.name}</button></td><td>{money(row.opening_balance,currency)}</td><td>{money(row.period_debit,currency)}</td><td>{money(row.period_credit,currency)}</td><td>{money(row.closing_balance,currency)}</td></tr>)}</tbody>
          </table></div>
        </section>
        {accountStatement && <section className="nova-gl-card">
          <div className="nova-gl-row"><strong>{accountStatement.account.code} · {accountStatement.account.name}</strong><button type="button" onClick={()=>setAccountStatement(null)}>×</button></div>
          <div className="nova-gl-scroll"><table className="nova-gl-table">
            <thead><tr><th>{t.date}</th><th>{t.description}</th><th>{t.totalDebit}</th><th>{t.totalCredit}</th><th>{t.balance}</th></tr></thead>
            <tbody>{accountStatement.transactions.map((line,index)=><tr key={line.entry_id+":"+index}>
              <td>{line.entry_date}</td><td>{line.entry_number}<br/>{line.description}</td>
              <td>{money(line.debit,currency)}</td><td>{money(line.credit,currency)}</td><td>{money(line.running_balance,currency)}</td>
            </tr>)}</tbody>
          </table></div>
        </section>}

        {canManageLedger && (
          <section className="nova-gl-card">
            <div className="nova-gl-row"><strong>{t.newEntry}</strong><span className="nova-gl-tag">{t.currency}: {currency}</span></div>
            {!periods.some(p=>p.status==="open") && <div className="nova-gl-error">{t.noPeriods}</div>}
            <form onSubmit={saveDraft}>
              <div className="nova-gl-grid">
                <label>{t.date}<input type="date" value={entryDate} onChange={e=>setEntryDate(e.target.value)} required /></label>
                <label>{t.period}<select value={periodId} onChange={e=>setPeriodId(e.target.value)} required>
                  <option value="">—</option>{periods.filter(p=>p.status==="open").map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
                </select></label>
                <label>{t.entryCurrency}<input value={entryCurrency} onChange={e=>setEntryCurrency(e.target.value.toUpperCase())} minLength={3} maxLength={3} required /></label>
                <label>{t.exchangeRate}<input type="number" min="0.00000001" step="0.00000001" value={entryExchangeRate} onChange={e=>setEntryExchangeRate(e.target.value)} required /></label>
              </div>
              <label style={{marginTop:10}}>{t.description}<input value={description} onChange={e=>setDescription(e.target.value)} minLength={3} maxLength={500} required /></label>
              {lines.map((line,index)=><div className="nova-gl-line" key={index}>
                <label>{t.account}<select value={line.account_id} onChange={e=>updateLine(index,"account_id",e.target.value)} required>
                  <option value="">—</option>{accounts.filter(a=>a.is_active).map(a=><option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
                </select></label>
                <label>{t.description}<input value={line.description} onChange={e=>updateLine(index,"description",e.target.value)} placeholder={description} /></label>
                <label>{t.debit}<input type="number" min="0" step="0.0001" value={line.debit} onChange={e=>updateLine(index,"debit",e.target.value)} /></label>
                <label>{t.credit}<input type="number" min="0" step="0.0001" value={line.credit} onChange={e=>updateLine(index,"credit",e.target.value)} /></label>
                <button type="button" onClick={()=>setLines(current=>current.length>2?current.filter((_,i)=>i!==index):current)} disabled={lines.length<=2}>{t.remove}</button>
              </div>)}
              <div className="nova-gl-actions">
                <button type="button" onClick={()=>setLines(current=>[...current,blankLine()])}>{t.addLine}</button>
                <span className="nova-gl-tag">{t.totalDebit}: {money(totalDebit,entryCurrency)} · {t.totalCredit}: {money(totalCredit,entryCurrency)} · {balanced ? "✓" : "—"}</span>
                <button className="primary" type="submit" disabled={busy || !periodId || !balanced || lines.some(x=>!x.account_id) || (entryCurrency.toUpperCase()===currency && Number(entryExchangeRate)!==1)}>{t.saveDraft}</button>
              </div>
            </form>
          </section>
        )}



        <section className="nova-gl-card">
          <strong>{t.journals}</strong>
          <div className="nova-gl-scroll"><table className="nova-gl-table"><thead><tr><th>{t.date}</th><th>{t.description}</th><th>{t.totalDebit}</th><th>{t.totalCredit}</th><th>{t.period}</th><th>{t.post}</th></tr></thead>
            <tbody>{entries.length ? entries.map(entry=><tr key={entry.id}>
              <td>{entry.entry_date}</td><td>{entry.entry_number}<br/>{entry.description}</td>
              <td>{money(entry.total_debit,entry.currency)}<br/><small>{money(entry.total_base_debit,entry.base_currency)} {entry.base_currency}</small></td><td>{money(entry.total_credit,entry.currency)}<br/><small>{money(entry.total_base_credit,entry.base_currency)} {entry.base_currency}</small></td>
              <td><span className="nova-gl-tag">{entry.status==="posted"?t.posted:t.draft}</span></td>
              <td>{entry.status==="draft" && canManageLedger ? <div className="nova-gl-actions"><button type="button" className="primary" onClick={()=>postEntry(entry.id)} disabled={busy}>{t.post}</button><button type="button" onClick={()=>deleteDraft(entry.id)} disabled={busy}>{t.deleteDraft}</button></div> : entry.status==="posted" && canManageLedger ? <button type="button" onClick={()=>reverseEntry(entry.id)} disabled={busy}>{t.reverse}</button> : entry.status==="posted" ? "✓" : t.draft}</td>
            </tr>) : <tr><td colSpan="6">{t.noEntries}</td></tr>}</tbody>
          </table></div>
        </section>
      </>}
    </div>
  );
}
