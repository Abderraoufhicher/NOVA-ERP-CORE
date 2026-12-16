
import { useEffect, useMemo, useState } from "react";
import {
  FileSpreadsheet,
  Plus,
  RefreshCw,
  Scale,
  CheckCircle2,
  AlertCircle,
  Eye,
  X,
} from "lucide-react";

import DocumentActionBar from "./DocumentActionBar";
import { openDocumentWindow } from "./documentPrint";
import { formatAgentReport } from "./agentReportFormat";

import {
  getRFQQuotations,
  createRFQQuotation,
  compareRFQQuotations,
  submitAgentTask,
  getQuotationScoringProfiles,
  createQuotationScoringProfile,
  updateQuotationScoringProfile,
  setDefaultQuotationScoringProfile,
  deleteQuotationScoringProfile,
} from "./services/api";

const translations = {
  ar: {
    title: "عروض أسعار الموردين",
    subtitle: "تسجيل العروض المستلمة ومقارنتها",
    add: "تسجيل عرض سعر",
    refresh: "تحديث",
    compare: "مقارنة العروض",
    supplier: "المورد",
    selectSupplier: "اختر المورد",
    quotationNo: "رقم عرض المورد",
    deliveryDays: "مدة التوريد بالأيام",
    paymentTerms: "شروط الدفع",
    deliveryTerms: "شروط التسليم",
    validity: "صلاحية العرض حتى",
    tax: "الضريبة",
    discount: "الخصم",
    notes: "ملاحظات المورد",
    items: "الأصناف والأسعار",
    item: "الصنف",
    quantity: "الكمية",
    unit: "الوحدة",
    unitPrice: "سعر الوحدة",
    lineTotal: "الإجمالي",
    save: "حفظ العرض",
    cancel: "إلغاء",
    total: "الإجمالي النهائي",
    noQuotes: "لم يتم تسجيل عروض أسعار لهذا الطلب بعد.",
    noInvitations: "لا يوجد موردون مدعوون لهذا الطلب.",
    noItems: "لا توجد أصناف في طلب الأسعار.",
    loading: "جارٍ تحميل عروض الأسعار...",
    saving: "جارٍ الحفظ...",
    success: "تم حفظ عرض السعر بنجاح.",
    compareSuccess: "تمت مقارنة العروض بنجاح.",
    error: "تعذر تنفيذ العملية.",
    score: "النتيجة",
    rank: "الترتيب",
    recommendation: "التوصية الحسابية",
    recommendedNote: "هذه نتيجة مساعدة لاتخاذ القرار وليست اعتماداً نهائياً للمورد.",
    submitted: "مستلم",
    noCompare: "لا توجد عروض مسجلة قابلة للمقارنة.",
    comparisonNote: "يمكنك ضبط أوزان التقييم لكل طلب عروض. يجب أن يكون مجموع الأوزان 100%.",
    weightsTitle: "أوزان التقييم (%)", weightPrice: "السعر", weightDelivery: "مدة التوريد", weightPayment: "شروط الدفع", weightDeliveryTerms: "شروط التسليم", weightValidity: "صلاحية العرض", weightCompleteness: "اكتمال العرض", weightTotal: "المجموع", profileName: "اسم ملف التقييم", saveProfile: "حفظ الأوزان كملف", savedProfiles: "ملفات التقييم المحفوظة", chooseProfile: "اختر ملف تقييم", setDefaultProfile: "جعله الافتراضي", deleteProfile: "حذف الملف", updateProfile: "تحديث الملف المحدد", profileUpdated: "تم تحديث ملف التقييم.", profileSaved: "تم حفظ ملف التقييم.", profileDefaulted: "تم تعيين ملف التقييم الافتراضي.", profileDeleted: "تم حذف ملف التقييم.",
    currency: "العملة",
    received: "تاريخ الاستلام",
    preview: "معاينة",
    close: "إغلاق",
    details: "تفاصيل العرض",
    quotationDetails: "بيانات العرض",
    financialDetails: "البيانات المالية",
    supplierDetails: "بيانات المورد",
    validityLabel: "تاريخ انتهاء الصلاحية",
    subtotal: "المجموع قبل الضريبة والخصم",
    notAvailable: "غير محدد",
    quotationCount: "عدد العروض",
    agentReport: "ملخص تحليل الوكيل",
  },
  fr: {
    title: "Offres des fournisseurs",
    subtitle: "Saisir et comparer les offres reçues",
    add: "Saisir une offre",
    refresh: "Actualiser",
    compare: "Comparer les offres",
    supplier: "Fournisseur",
    selectSupplier: "Choisir un fournisseur",
    quotationNo: "N° de l'offre",
    deliveryDays: "Délai de livraison (jours)",
    paymentTerms: "Conditions de paiement",
    deliveryTerms: "Conditions de livraison",
    validity: "Validité jusqu'au",
    tax: "Taxe",
    discount: "Remise",
    notes: "Notes du fournisseur",
    items: "Articles et prix",
    item: "Article",
    quantity: "Quantité",
    unit: "Unité",
    unitPrice: "Prix unitaire",
    lineTotal: "Total",
    save: "Enregistrer l'offre",
    cancel: "Annuler",
    total: "Total final",
    noQuotes: "Aucune offre n'a encore été enregistrée.",
    noInvitations: "Aucun fournisseur invité.",
    noItems: "Aucun article dans cette demande.",
    loading: "Chargement des offres...",
    saving: "Enregistrement...",
    success: "Offre enregistrée avec succès.",
    compareSuccess: "Comparaison terminée.",
    error: "Impossible d'effectuer l'opération.",
    score: "Score",
    rank: "Classement",
    recommendation: "Recommandation calculée",
    recommendedNote: "Cette recommandation aide à la décision et ne constitue pas une attribution finale.",
    submitted: "Reçue",
    noCompare: "Aucune offre à comparer.",
    comparisonNote: "Définissez la pondération pour cette demande. Le total doit être égal à 100 %.",
    weightsTitle: "Pondération (%)", weightPrice: "Prix", weightDelivery: "Délai", weightPayment: "Conditions de paiement", weightDeliveryTerms: "Conditions de livraison", weightValidity: "Validité", weightCompleteness: "Complétude", weightTotal: "Total", profileName: "Nom du profil", saveProfile: "Enregistrer le profil", savedProfiles: "Profils enregistrés", chooseProfile: "Choisir un profil", setDefaultProfile: "Définir par défaut", deleteProfile: "Supprimer le profil", updateProfile: "Mettre à jour le profil", profileUpdated: "Profil mis à jour.", profileSaved: "Profil enregistré.", profileDefaulted: "Profil par défaut défini.", profileDeleted: "Profil supprimé.",
    currency: "Devise",
    received: "Date de réception",
    preview: "Aperçu",
    close: "Fermer",
    details: "Détails de l'offre",
    quotationDetails: "Informations de l'offre",
    financialDetails: "Informations financières",
    supplierDetails: "Informations fournisseur",
    validityLabel: "Date de validité",
    subtotal: "Sous-total avant taxe et remise",
    notAvailable: "Non précisé",
    quotationCount: "Nombre d'offres",
    agentReport: "Résumé de l'analyse",
  },
  en: {
    title: "Supplier Quotations",
    subtitle: "Record received quotations and compare offers",
    add: "Record quotation",
    refresh: "Refresh",
    compare: "Compare quotations",
    supplier: "Supplier",
    selectSupplier: "Select supplier",
    quotationNo: "Supplier quotation number",
    deliveryDays: "Delivery time (days)",
    paymentTerms: "Payment terms",
    deliveryTerms: "Delivery terms",
    validity: "Valid until",
    tax: "Tax",
    discount: "Discount",
    notes: "Supplier notes",
    items: "Items and prices",
    item: "Item",
    quantity: "Quantity",
    unit: "Unit",
    unitPrice: "Unit price",
    lineTotal: "Line total",
    save: "Save quotation",
    cancel: "Cancel",
    total: "Final total",
    noQuotes: "No quotations have been recorded for this RFQ.",
    noInvitations: "No suppliers were invited to this RFQ.",
    noItems: "No items in this RFQ.",
    loading: "Loading quotations...",
    saving: "Saving...",
    success: "Quotation saved successfully.",
    compareSuccess: "Quotations compared successfully.",
    error: "The operation could not be completed.",
    score: "Score",
    rank: "Rank",
    recommendation: "Calculated recommendation",
    recommendedNote: "This is decision support, not a final supplier award.",
    submitted: "Received",
    noCompare: "No quotations are available for comparison.",
    comparisonNote: "Set the scoring weights for this RFQ. The total must equal 100%.",
    weightsTitle: "Scoring weights (%)", weightPrice: "Price", weightDelivery: "Delivery time", weightPayment: "Payment terms", weightDeliveryTerms: "Delivery terms", weightValidity: "Validity", weightCompleteness: "Completeness", weightTotal: "Total", profileName: "Profile name", saveProfile: "Save as profile", savedProfiles: "Saved scoring profiles", chooseProfile: "Select a scoring profile", setDefaultProfile: "Set as default", deleteProfile: "Delete profile", updateProfile: "Update selected profile", profileUpdated: "Scoring profile updated.", profileSaved: "Scoring profile saved.", profileDefaulted: "Default scoring profile updated.", profileDeleted: "Scoring profile deleted.",
    currency: "Currency",
    received: "Received",
    preview: "Preview",
    close: "Close",
    details: "Quotation details",
    quotationDetails: "Quotation information",
    financialDetails: "Financial information",
    supplierDetails: "Supplier information",
    validityLabel: "Validity date",
    subtotal: "Subtotal before tax and discount",
    notAvailable: "Not specified",
    quotationCount: "Number of quotations",
    agentReport: "Agent analysis summary",
  },
};

const numberValue = (value) => {
  const number = Number(value);
  return Number.isFinite(number) ? number : 0;
};

const formatDate = (value, language) => {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleDateString(
    language === "ar" ? "ar" : language === "fr" ? "fr-FR" : "en",
    { year: "numeric", month: "short", day: "numeric" }
  );
};

const displayValue = (value, fallback = "—") =>
  value === null || value === undefined || value === "" ? fallback : value;

export default function QuotationsWorkspace({
  company,
  rfq,
  suppliers = [],
  language = "ar",
}) {
  const t = translations[language] || translations.ar;
  const rtl = language === "ar";

  const [quotations, setQuotations] = useState([]);
  const [comparison, setComparison] = useState(null);
  const [agentAnalysis, setAgentAnalysis] = useState(null);
  const [agentAnalysisError, setAgentAnalysisError] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [selectedInvitation, setSelectedInvitation] = useState("");
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [previewQuotation, setPreviewQuotation] = useState(null);
  const [selectedQuotationId, setSelectedQuotationId] = useState("");
  const [comparisonWeights, setComparisonWeights] = useState({ price: 50, delivery: 25, payment_terms: 0, delivery_terms: 0, validity: 15, completeness: 10 });
  const [scoringProfiles, setScoringProfiles] = useState([]);
  const [selectedScoringProfileId, setSelectedScoringProfileId] = useState("");
  const [scoringProfileName, setScoringProfileName] = useState("");

  const [form, setForm] = useState({
    quotation_number: "",
    delivery_days: "",
    payment_terms: "",
    delivery_terms: "",
    validity_until: "",
    tax_amount: "0",
    discount_amount: "0",
    supplier_notes: "",
    prices: {},
  });

  const supplierById = useMemo(
    () => new Map(suppliers.map((supplier) => [supplier.id, supplier])),
    [suppliers]
  );

  const selectedQuotation = quotations.find((item) => String(item.id) === String(selectedQuotationId));

  function printSelectedQuotation(autoPrint) {
    if (!selectedQuotation) return;
    const quotation = selectedQuotation;
    const supplier = getQuotationSupplier(quotation);
    openDocumentWindow({
      title: quotation.quotation_number || t.quotationNo,
      language,
      autoPrint,
      fields: [[t.supplier, supplier?.name || t.notAvailable], [t.quotationNo, quotation.quotation_number], [t.currency, quotation.currency || rfq.currency], [t.deliveryDays, quotation.delivery_days], [t.paymentTerms, quotation.payment_terms], [t.deliveryTerms, quotation.delivery_terms], [t.validity, formatDate(quotation.validity_until, language)], [t.received, formatDate(quotation.received_at, language)], [t.subtotal, getQuotationSubtotal(quotation)], [t.total, quotation.total_amount], [t.notes, quotation.supplier_notes]],
      columns: [t.item, t.specification || t.description, t.quantity, t.unit, t.unitPrice, t.lineTotal],
      rows: (quotation.items || []).map((item) => [item.item_description || item.description || "—", item.specification || "—", item.quantity, item.unit, item.unit_price, item.line_total]),
    });
  }

  const invitations = rfq?.suppliers || [];
  const rfqItems = rfq?.items || [];

  const usedInvitationIds = new Set(
    quotations.map((quotation) => quotation.rfq_supplier_id)
  );

  const availableInvitations = invitations.filter(
    (invitation) => !usedInvitationIds.has(invitation.id)
  );

  async function loadQuotations() {
    if (!company?.id || !rfq?.id) return;

    setLoading(true);
    setError("");

    try {
      const result = await getRFQQuotations(company.id, rfq.id);
      setQuotations(Array.isArray(result) ? result : []);
      setComparison(null);
      setAgentAnalysis(null);
      setAgentAnalysisError("");
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }

  async function loadScoringProfiles() {
    if (!company?.id) return;
    try {
      const result = await getQuotationScoringProfiles(company.id);
      const rows = Array.isArray(result) ? result : [];
      setScoringProfiles(rows);
      const defaultProfile = rows.find((profile) => profile.is_default);
      if (defaultProfile) {
        setSelectedScoringProfileId(defaultProfile.id);
        setComparisonWeights((current) => ({
          ...current,
          ...Object.fromEntries(Object.entries(defaultProfile.weights || {}).map(([key, value]) => [key, Number(value)])),
        }));
      }
    } catch (err) {
      setError(err.message || t.error);
    }
  }

  useEffect(() => {
    loadQuotations();
    loadScoringProfiles();
  }, [company?.id, rfq?.id]);

  function updateField(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
  }

  function updatePrice(itemId, value) {
    setForm((current) => ({
      ...current,
      prices: {
        ...current.prices,
        [itemId]: value,
      },
    }));
  }

  function resetForm() {
    setForm({
      quotation_number: "",
      delivery_days: "",
      payment_terms: "",
      delivery_terms: "",
      validity_until: "",
      tax_amount: "0",
      discount_amount: "0",
      supplier_notes: "",
      prices: {},
    });
    setSelectedInvitation("");
    setFormOpen(false);
  }

  const calculatedSubtotal = rfqItems.reduce((sum, item) => {
    const unitPrice = numberValue(form.prices[item.id]);
    return sum + numberValue(item.quantity) * unitPrice;
  }, 0);

  const calculatedTotal =
    calculatedSubtotal +
    numberValue(form.tax_amount) -
    numberValue(form.discount_amount);

  async function submitQuotation(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    if (!selectedInvitation) {
      setError(t.selectSupplier);
      return;
    }

    if (
      rfqItems.length === 0 ||
      rfqItems.some(
        (item) =>
          form.prices[item.id] === "" ||
          form.prices[item.id] === undefined ||
          !Number.isFinite(Number(form.prices[item.id])) ||
          Number(form.prices[item.id]) < 0
      )
    ) {
      setError(t.noItems);
      return;
    }

    if (
      numberValue(form.discount_amount) >
      calculatedSubtotal + numberValue(form.tax_amount)
    ) {
      setError(t.error);
      return;
    }

    setSaving(true);

    try {
      const payload = {
        quotation_number: form.quotation_number.trim() || null,
        currency: rfq.currency,
        tax_amount: numberValue(form.tax_amount),
        discount_amount: numberValue(form.discount_amount),
        delivery_days:
          form.delivery_days === "" ? null : Number(form.delivery_days),
        payment_terms: form.payment_terms.trim() || null,
        delivery_terms: form.delivery_terms.trim() || null,
        validity_until: form.validity_until
          ? new Date(form.validity_until).toISOString()
          : null,
        supplier_notes: form.supplier_notes.trim() || null,
        items: rfqItems.map((item) => ({
          rfq_item_id: item.id,
          quoted_description: item.item_description,
          quoted_specification: item.specification || null,
          quantity: Number(item.quantity),
          unit: item.unit,
          unit_price: Number(form.prices[item.id]),
          lead_time_days: null,
          notes: null,
        })),
      };

      await createRFQQuotation(
        company.id,
        rfq.id,
        selectedInvitation,
        payload
      );

      resetForm();
      await loadQuotations();
      setNotice(t.success);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  function applyScoringProfile(profileId) {
    setSelectedScoringProfileId(profileId);
    const profile = scoringProfiles.find((item) => item.id === profileId);
    setScoringProfileName(profile?.name || "");
    if (profile?.weights) {
      setComparisonWeights((current) => ({
        ...current,
        ...Object.fromEntries(Object.entries(profile.weights).map(([key, value]) => [key, Number(value)])),
      }));
    }
  }

  async function handleUpdateScoringProfile() {
    if (!selectedScoringProfileId) return;
    const current = scoringProfiles.find((item) => item.id === selectedScoringProfileId);
    const name = scoringProfileName.trim() || current?.name;
    setSaving(true); setError(""); setNotice("");
    try {
      await updateQuotationScoringProfile(company.id, selectedScoringProfileId, { name, weights: comparisonWeights });
      await loadScoringProfiles();
      setNotice(t.profileUpdated);
    } catch (err) { setError(err.message || t.error); }
    finally { setSaving(false); }
  }

  async function handleSaveScoringProfile() {
    const name = scoringProfileName.trim();
    if (name.length < 2) {
      setError(language === "ar" ? "أدخل اسماً لا يقل عن حرفين." : language === "fr" ? "Saisissez un nom d'au moins deux caractères." : "Enter a name of at least two characters.");
      return;
    }
    setSaving(true); setError(""); setNotice("");
    try {
      const created = await createQuotationScoringProfile(company.id, { name, weights: comparisonWeights, is_default: false });
      await loadScoringProfiles();
      setSelectedScoringProfileId(created.id);
      setScoringProfileName("");
      setNotice(t.profileSaved);
    } catch (err) {
      setError(err.message || t.error);
    } finally { setSaving(false); }
  }

  async function handleSetDefaultScoringProfile() {
    if (!selectedScoringProfileId) return;
    setSaving(true); setError(""); setNotice("");
    try {
      await setDefaultQuotationScoringProfile(company.id, selectedScoringProfileId);
      await loadScoringProfiles();
      setNotice(t.profileDefaulted);
    } catch (err) { setError(err.message || t.error); }
    finally { setSaving(false); }
  }

  async function handleDeleteScoringProfile() {
    if (!selectedScoringProfileId) return;
    if (!window.confirm(language === "ar" ? "هل تريد حذف ملف التقييم المحدد؟" : language === "fr" ? "Supprimer le profil sélectionné ?" : "Delete the selected scoring profile?")) return;
    setSaving(true); setError(""); setNotice("");
    try {
      await deleteQuotationScoringProfile(company.id, selectedScoringProfileId);
      setSelectedScoringProfileId("");
      await loadScoringProfiles();
      setNotice(t.profileDeleted);
    } catch (err) { setError(err.message || t.error); }
    finally { setSaving(false); }
  }

  async function handleCompare() {
    setError("");
    setNotice("");
    const weightTotal = Object.values(comparisonWeights).reduce((sum, value) => sum + Number(value || 0), 0);
    if (Object.values(comparisonWeights).some((value) => !Number.isFinite(Number(value)) || Number(value) < 0 || Number(value) > 100) || Math.abs(weightTotal - 100) > 0.0001) {
      setError(language === "ar" ? "يجب أن تكون كل الأوزان بين 0 و100 وأن يساوي مجموعها 100%." : language === "fr" ? "Chaque poids doit être entre 0 et 100 et le total doit être égal à 100 %." : "Each weight must be between 0 and 100 and the total must equal 100%.");
      return;
    }
    setSaving(true);

    try {
      const result = await compareRFQQuotations(company.id, rfq.id, {
        weights: Object.fromEntries(Object.entries(comparisonWeights).map(([key, value]) => [key, Number(value)])),
      });
      setComparison(result);
      // Run the existing Quotation Analysis specialist once per RFQ line,
      // so different materials and units are never mixed in one calculation.
      try {
        if (!rfqItems.length || !quotations.length) throw new Error("لا توجد بيانات أصناف وعروض كافية لتحليل الوكيل.");
        const agentReports = await Promise.all(rfqItems.map(async (rfqItem) => {
          const agentPayload = {
            request_id: String(rfq.rfq_number || rfq.id) + "-" + String(rfqItem.id) + "-quotation-analysis-" + Date.now(),
            rfq_id: rfq.id,
            quantity: Number(rfqItem.quantity),
            quotations: quotations.map((quotation) => {
              const line = (quotation.items || []).find((item) => String(item.rfq_item_id) === String(rfqItem.id));
              const invitation = invitations.find((item) => String(item.id) === String(quotation.rfq_supplier_id));
              const supplier = invitation ? supplierById.get(invitation.supplier_id) : null;
              return {
                supplier_name: supplier?.name || "Supplier",
                unit_price: Number(line?.unit_price ?? 0),
                currency: quotation.currency || rfq.currency,
                delivery_days: Number(line?.lead_time_days ?? quotation.delivery_days ?? 0),
                payment_terms: quotation.payment_terms || "",
                quotation_reference: quotation.quotation_number || quotation.id,
              };
            }).filter((item) => item.unit_price > 0),
          };
          if (!agentPayload.quotations.length) return { item_id: rfqItem.id, item_description: rfqItem.item_description, skipped: true, reason: "No comparable line prices" };
          const result = await submitAgentTask(company.id, "quotes", agentPayload);
          return { item_id: rfqItem.id, item_description: rfqItem.item_description, ...result };
        }));
        setAgentAnalysis(agentReports);
        setAgentAnalysisError("");
      } catch (agentError) {
        setAgentAnalysisError(agentError.message || "تعذر تشغيل وكيل تحليل العروض. يمكنك مراجعة المقارنة الحسابية أدناه.");
      }
      setNotice(t.compareSuccess);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  function getQuotationSupplier(quotation) {
    const invitation = invitations.find(
      (item) => item.id === quotation.rfq_supplier_id
    );
    return invitation
      ? supplierById.get(invitation.supplier_id)
      : null;
  }

  function getQuotationSubtotal(quotation) {
    if (Array.isArray(quotation.items) && quotation.items.length) {
      return quotation.items.reduce(
        (sum, item) =>
          sum +
          numberValue(item.quantity) * numberValue(item.unit_price),
        0
      );
    }
    return (
      numberValue(quotation.total_amount) -
      numberValue(quotation.tax_amount) +
      numberValue(quotation.discount_amount)
    );
  }

  const styles = `
    .nova-quotes{margin:12px 0 20px;padding:13px;border:1px solid var(--border-color,rgba(130,130,150,.22));border-radius:12px;background:var(--card-bg,rgba(120,120,140,.035));font-size:12px}
    .nova-quotes *{box-sizing:border-box}
    .nova-quotes-head,.nova-quotes-actions,.nova-quotes-row{display:flex;align-items:center;justify-content:space-between;gap:9px;flex-wrap:wrap}
    .nova-quotes h3{font-size:14px;margin:0 0 4px}
    .nova-quotes h4{font-size:13px;margin:13px 0 8px}
    .nova-quotes p{font-size:11px;line-height:1.65;opacity:.78;margin:5px 0}
    .nova-quotes-btn{border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:8px;padding:7px 10px;background:var(--input-bg,transparent);color:inherit;font:inherit;font-size:11px;font-weight:650;display:inline-flex;align-items:center;gap:6px;cursor:pointer}
    .nova-quotes-btn.primary{background:#6752d5;border-color:#6752d5;color:#fff}
    .nova-quotes-btn:disabled{opacity:.55;cursor:wait}
    .nova-quotes-form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px;margin-top:13px}
    .nova-quotes-weights{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:9px;margin-top:10px}
    .nova-quotes-field{display:flex;flex-direction:column;gap:5px;min-width:0}
    .nova-quotes-field.full{grid-column:1/-1}
    .nova-quotes-field label{font-size:11px;font-weight:650}
    .nova-quotes-field input,.nova-quotes-field select,.nova-quotes-field textarea{width:100%;padding:8px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:7px;background:var(--input-bg,transparent);color:inherit;font:inherit;font-size:12px}
    .nova-quotes-field textarea{min-height:54px;resize:vertical}
    .nova-quotes-table-wrap{overflow-x:auto;margin:10px 0}
    .nova-quotes-table{width:100%;border-collapse:collapse;min-width:550px;font-size:11px}
    .nova-quotes-table th,.nova-quotes-table td{padding:8px;border-bottom:1px solid var(--border-color,rgba(130,130,150,.2));text-align:start;vertical-align:middle}
    .nova-quotes-table th{opacity:.75}
    .nova-quotes-table input{width:105px;max-width:100%;padding:7px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:7px;background:var(--input-bg,transparent);color:inherit}
    .nova-quotes-card{border:1px solid var(--border-color,rgba(130,130,150,.2));border-radius:9px;padding:10px;margin:8px 0;background:var(--card-bg,transparent)}
    .nova-quotes-tag{display:inline-flex;align-items:center;padding:3px 7px;border-radius:20px;background:rgba(103,82,213,.13);color:#a99bf4;font-size:10px;font-weight:700}
    .nova-quotes-alert{padding:8px 10px;border-radius:8px;margin:9px 0;font-size:11px;display:flex;gap:7px;align-items:flex-start}
    .nova-quotes-alert.error{background:rgba(220,65,65,.1);color:#e36b6b}
    .nova-quotes-alert.success{background:rgba(35,165,110,.1);color:#31ae7b}
    .nova-quotes-total{font-weight:750;font-size:13px}
    .nova-quotes-card-title{font-size:12px;font-weight:700}
    .nova-quotes-card-meta{display:flex;flex-wrap:wrap;gap:6px 14px;margin:7px 0;color:var(--text-secondary,inherit);font-size:10px}
    .nova-quotes-preview-backdrop{position:fixed;inset:0;z-index:9999;background:rgba(0,0,0,.58);display:flex;align-items:center;justify-content:center;padding:16px}
    .nova-quotes-preview-dialog{width:min(760px,100%);max-height:88vh;overflow:auto;background:var(--card-bg,#fff);color:var(--text-color,inherit);border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:13px;box-shadow:0 18px 60px rgba(0,0,0,.28)}
    .nova-quotes-preview-header{position:sticky;top:0;z-index:1;display:flex;align-items:center;justify-content:space-between;gap:10px;padding:12px 15px;background:var(--card-bg,#fff);border-bottom:1px solid var(--border-color,rgba(130,130,150,.2))}
    .nova-quotes-preview-header strong{font-size:13px}
    .nova-quotes-preview-close{border:0;background:transparent;color:inherit;cursor:pointer;padding:5px;display:flex}
    .nova-quotes-preview-body{padding:14px}
    .nova-quotes-preview-section{border:1px solid var(--border-color,rgba(130,130,150,.18));border-radius:9px;padding:10px;margin-bottom:10px}
    .nova-quotes-preview-section h4{margin:0 0 9px;font-size:11px}
    .nova-quotes-preview-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
    .nova-quotes-preview-field{min-width:0}
    .nova-quotes-preview-label{font-size:10px;opacity:.65;margin-bottom:3px}
    .nova-quotes-preview-value{font-size:11px;white-space:pre-wrap;overflow-wrap:anywhere}
    .nova-quotes-preview-table{width:100%;border-collapse:collapse;font-size:10px;min-width:450px}
    .nova-quotes-preview-table th,.nova-quotes-preview-table td{padding:7px;text-align:start;border-bottom:1px solid var(--border-color,rgba(130,130,150,.17))}
    .nova-quotes-preview-table-wrap{overflow-x:auto}
    .nova-quotes-preview-footer{display:flex;justify-content:flex-end;padding:10px 14px;border-top:1px solid var(--border-color,rgba(130,130,150,.2))}
    .nova-quotes-result{border:1px solid var(--border-color,rgba(130,130,150,.2));border-radius:9px;padding:10px;margin:8px 0}
    .nova-quotes-result.best{border-color:#31ae7b}
    @media(max-width:600px){.nova-quotes-form,.nova-quotes-preview-grid{grid-template-columns:1fr}.nova-quotes-field.full{grid-column:auto}.nova-quotes-preview-backdrop{padding:7px}.nova-quotes-preview-dialog{max-height:94vh}}
  `;

  return (
    <>
      <style>{styles}</style>

      <section className="nova-quotes" dir={rtl ? "rtl" : "ltr"}>
        <div className="nova-quotes-head">
          <div>
            <h3>
              <FileSpreadsheet size={15} style={{ verticalAlign: "middle" }} />{" "}
              {t.title}
            </h3>
            <p>{t.subtitle}</p>
          </div>

          <div className="nova-quotes-actions">
            <button
              type="button"
              className="nova-quotes-btn"
              onClick={loadQuotations}
              disabled={loading || saving}
            >
              <RefreshCw size={13} /> {t.refresh}
            </button>

            {rfq?.status === "issued" && availableInvitations.length > 0 && (
              <button
                type="button"
                className="nova-quotes-btn primary"
                onClick={() => setFormOpen((value) => !value)}
              >
                <Plus size={13} /> {t.add}
              </button>
            )}
          </div>
        </div>

        <DocumentActionBar language={language} selectedLabel={selectedQuotation ? (t.quotationNo + ": " + (selectedQuotation.quotation_number || selectedQuotation.id)) : ""} onView={selectedQuotation ? () => setPreviewQuotation(selectedQuotation) : undefined} onDownload={selectedQuotation ? () => printSelectedQuotation(true) : undefined} onPrint={selectedQuotation ? () => printSelectedQuotation(true) : undefined} disabled={!selectedQuotation} />

        {error && (
          <div className="nova-quotes-alert error">
            <AlertCircle size={14} /> {error}
          </div>
        )}

        {notice && (
          <div className="nova-quotes-alert success">
            <CheckCircle2 size={14} /> {notice}
          </div>
        )}

        {formOpen && (
          <form onSubmit={submitQuotation}>
            <div className="nova-quotes-form">
              <div className="nova-quotes-field full">
                <label>{t.supplier} *</label>
                <select
                  value={selectedInvitation}
                  onChange={(event) => setSelectedInvitation(event.target.value)}
                  required
                >
                  <option value="">{t.selectSupplier}</option>
                  {availableInvitations.map((invitation) => {
                    const supplier = supplierById.get(invitation.supplier_id);
                    return (
                      <option key={invitation.id} value={invitation.id}>
                        {supplier?.name || invitation.supplier_id}
                      </option>
                    );
                  })}
                </select>
              </div>

              <div className="nova-quotes-field">
                <label>{t.quotationNo}</label>
                <input
                  value={form.quotation_number}
                  onChange={(event) =>
                    updateField("quotation_number", event.target.value)
                  }
                  maxLength={100}
                />
              </div>

              <div className="nova-quotes-field">
                <label>{t.deliveryDays}</label>
                <input
                  type="number"
                  min="0"
                  step="1"
                  value={form.delivery_days}
                  onChange={(event) =>
                    updateField("delivery_days", event.target.value)
                  }
                />
              </div>

              <div className="nova-quotes-field">
                <label>{t.paymentTerms}</label>
                <textarea
                  value={form.payment_terms}
                  onChange={(event) =>
                    updateField("payment_terms", event.target.value)
                  }
                />
              </div>

              <div className="nova-quotes-field">
                <label>{t.deliveryTerms}</label>
                <textarea
                  value={form.delivery_terms}
                  onChange={(event) =>
                    updateField("delivery_terms", event.target.value)
                  }
                />
              </div>

              <div className="nova-quotes-field">
                <label>{t.validity}</label>
                <input
                  type="datetime-local"
                  value={form.validity_until}
                  onChange={(event) =>
                    updateField("validity_until", event.target.value)
                  }
                />
              </div>

              <div className="nova-quotes-field">
                <label>{t.tax}</label>
                <input
                  type="number"
                  min="0"
                  step="0.0001"
                  value={form.tax_amount}
                  onChange={(event) =>
                    updateField("tax_amount", event.target.value)
                  }
                />
              </div>

              <div className="nova-quotes-field">
                <label>{t.discount}</label>
                <input
                  type="number"
                  min="0"
                  step="0.0001"
                  value={form.discount_amount}
                  onChange={(event) =>
                    updateField("discount_amount", event.target.value)
                  }
                />
              </div>

              <div className="nova-quotes-field full">
                <label>{t.notes}</label>
                <textarea
                  value={form.supplier_notes}
                  onChange={(event) =>
                    updateField("supplier_notes", event.target.value)
                  }
                />
              </div>
            </div>

            <h4>{t.items}</h4>

            {rfqItems.length === 0 ? (
              <p>{t.noItems}</p>
            ) : (
              <div className="nova-quotes-table-wrap">
                <table className="nova-quotes-table">
                  <thead>
                    <tr>
                      <th>{t.item}</th>
                      <th>{t.quantity}</th>
                      <th>{t.unit}</th>
                      <th>{t.unitPrice} ({rfq.currency})</th>
                      <th>{t.lineTotal}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rfqItems.map((item) => (
                      <tr key={item.id}>
                        <td>
                          <strong>{item.item_description}</strong>
                          {item.specification && <p>{item.specification}</p>}
                        </td>
                        <td>{item.quantity}</td>
                        <td>{item.unit}</td>
                        <td>
                          <input
                            type="number"
                            min="0"
                            step="0.0001"
                            required
                            value={form.prices[item.id] ?? ""}
                            onChange={(event) =>
                              updatePrice(item.id, event.target.value)
                            }
                          />
                        </td>
                        <td>
                          {(
                            numberValue(item.quantity) *
                            numberValue(form.prices[item.id])
                          ).toFixed(2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="nova-quotes-row">
              <span>{t.currency}: {rfq.currency}</span>
              <strong className="nova-quotes-total">
                {t.total}: {calculatedTotal.toFixed(2)} {rfq.currency}
              </strong>
            </div>

            <div className="nova-quotes-actions" style={{ marginTop: 12 }}>
              <button
                type="button"
                className="nova-quotes-btn"
                onClick={resetForm}
              >
                {t.cancel}
              </button>
              <button
                type="submit"
                className="nova-quotes-btn primary"
                disabled={saving || rfqItems.length === 0}
              >
                <Plus size={13} /> {saving ? t.saving : t.save}
              </button>
            </div>
          </form>
        )}

        {loading && <p>{t.loading}</p>}

        {!loading && quotations.length === 0 && (
          <div className="nova-quotes-card">
            <p>{t.noQuotes}</p>
          </div>
        )}

        {!loading && quotations.length > 0 && (
          <div className="nova-quotes-card-meta">
            <span>{t.quotationCount}: {quotations.length}</span>
          </div>
        )}

        {quotations.map((quotation) => {
          const supplier = getQuotationSupplier(quotation);

          return (
            <article className="nova-quotes-card" key={quotation.id}>
              <div className="nova-quotes-row">
                <div style={{ display: "flex", alignItems: "flex-start", gap: 8 }}>
                  <input type="checkbox" aria-label={quotation.quotation_number || t.quotationNo} checked={String(selectedQuotationId) === String(quotation.id)} onChange={(event) => setSelectedQuotationId(event.target.checked ? quotation.id : "")} />
                  <div className="nova-quotes-card-title">
                    {supplier?.name || t.supplier}
                  </div>
                  <div className="nova-quotes-card-meta">
                    <span>
                      {t.quotationNo}:{" "}
                      {displayValue(quotation.quotation_number)}
                    </span>
                    <span>
                      {t.received}: {formatDate(quotation.received_at, language)}
                    </span>
                  </div>
                </div>
                <span className="nova-quotes-tag">{t.submitted}</span>
              </div>

              <div className="nova-quotes-row">
                <span>
                  {t.deliveryDays}: {displayValue(quotation.delivery_days)}
                </span>
                <strong className="nova-quotes-total">
                  {numberValue(quotation.total_amount).toFixed(2)}{" "}
                  {quotation.currency || rfq.currency}
                </strong>
              </div>

            </article>
          );
        })}

        {quotations.length > 0 && (
          <>
            <p>{t.comparisonNote}</p>
            <div className="nova-quotes-card">
              <strong>{t.weightsTitle}</strong>
              <div className="nova-quotes-weights">
                {[
                  ["price", t.weightPrice],
                  ["delivery", t.weightDelivery],
                  ["payment_terms", t.weightPayment],
                  ["delivery_terms", t.weightDeliveryTerms],
                  ["validity", t.weightValidity],
                  ["completeness", t.weightCompleteness],
                ].map(([key, label]) => (
                  <label className="nova-quotes-field" key={key}>
                    <span>{label}</span>
                    <input type="number" min="0" max="100" step="1" value={comparisonWeights[key]} onChange={(event) => setComparisonWeights((current) => ({ ...current, [key]: event.target.value }))} />
                  </label>
                ))}
              </div>
              <p aria-live="polite">{t.weightTotal}: {Object.values(comparisonWeights).reduce((sum, value) => sum + (Number(value) || 0), 0)}% / 100%</p>
              <div className="nova-quotes-weights">
                <label className="nova-quotes-field">
                  <span>{t.savedProfiles}</span>
                  <select value={selectedScoringProfileId} onChange={(event) => applyScoringProfile(event.target.value)}>
                    <option value="">{t.chooseProfile}</option>
                    {scoringProfiles.map((profile) => <option key={profile.id} value={profile.id}>{profile.name}{profile.is_default ? " ★" : ""}</option>)}
                  </select>
                </label>
                <label className="nova-quotes-field">
                  <span>{t.profileName}</span>
                  <input value={scoringProfileName} onChange={(event) => setScoringProfileName(event.target.value)} maxLength={120} />
                </label>
              </div>
              <div className="nova-quotes-actions">
                <button type="button" className="nova-quotes-btn" disabled={saving || !scoringProfileName.trim()} onClick={handleSaveScoringProfile}>{t.saveProfile}</button>
                <button type="button" className="nova-quotes-btn" disabled={saving || !selectedScoringProfileId} onClick={handleUpdateScoringProfile}>{t.updateProfile}</button>
                <button type="button" className="nova-quotes-btn" disabled={saving || !selectedScoringProfileId} onClick={handleSetDefaultScoringProfile}>{t.setDefaultProfile}</button>
                <button type="button" className="nova-quotes-btn" disabled={saving || !selectedScoringProfileId} onClick={handleDeleteScoringProfile}>{t.deleteProfile}</button>
              </div>
            </div>
            <button
              type="button"
              className="nova-quotes-btn primary"
              onClick={handleCompare}
              disabled={saving || quotations.length === 0}
            >
              <Scale size={13} /> {saving ? t.loading : t.compare}
            </button>
          </>
        )}

        {agentAnalysisError && <div className="nova-quotes-alert error" role="alert">{agentAnalysisError}</div>}
        {Array.isArray(agentAnalysis) && agentAnalysis.length > 0 && (
          <section className="nova-quotes-comparison" aria-live="polite">
            <h3>{t.agentReport}</h3>
            {agentAnalysis.map((report,index) => {
              const formatted = formatAgentReport(report, language);
              return <article key={report.item_id || index} className="nova-agent-report-item" style={{marginBottom:12}}>
                <strong>{report.item_description || t.item}</strong>
                <ul style={{margin:"6px 0",paddingInlineStart:20,lineHeight:1.8}}>
                  {formatted.lines.map((line,lineIndex)=><li key={lineIndex}>{line}</li>)}
                </ul>
                <small>{formatted.disclaimer}</small>
              </article>;
            })}
          </section>
        )}
        {comparison && (
          <div style={{ marginTop: 14 }}>
            <h4>{t.recommendation}</h4>

            {comparison.recommendation && (
              <div className="nova-quotes-result best">
                <strong>{comparison.recommendation.supplier_name}</strong>
                <div>
                  {t.score}:{" "}
                  {numberValue(
                    comparison.recommendation.weighted_score
                  ).toFixed(2)} / 100
                </div>
                <p>{t.recommendedNote}</p>
              </div>
            )}

            {(comparison.results || []).map((result) => (
              <div
                className={
                  result.rank === 1
                    ? "nova-quotes-result best"
                    : "nova-quotes-result"
                }
                key={result.quotation_id}
              >
                <div className="nova-quotes-row">
                  <strong>
                    {t.rank} {result.rank}: {result.supplier_name}
                  </strong>
                  <span className="nova-quotes-tag">
                    {numberValue(result.weighted_score).toFixed(2)} / 100
                  </span>
                </div>
                <div className="nova-quotes-row">
                  <span>
                    {numberValue(result.total_amount).toFixed(2)}{" "}
                    {result.currency}
                  </span>
                  <span>
                    {t.deliveryDays}: {displayValue(result.delivery_days)}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}

        {rfq?.status !== "issued" && quotations.length === 0 && (
          <p>{t.noInvitations}</p>
        )}
      </section>

      {previewQuotation && (
        <div
          className="nova-quotes-preview-backdrop"
          dir={rtl ? "rtl" : "ltr"}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) {
              setPreviewQuotation(null);
            }
          }}
        >
          <div
            className="nova-quotes-preview-dialog"
            role="dialog"
            aria-modal="true"
            aria-label={t.details}
          >
            <div className="nova-quotes-preview-header">
              <strong>{t.details}</strong>
              <button
                type="button"
                className="nova-quotes-preview-close"
                onClick={() => setPreviewQuotation(null)}
                aria-label={t.close}
              >
                <X size={17} />
              </button>
            </div>

            <div className="nova-quotes-preview-body">
              {(() => {
                const quotation = previewQuotation;
                const supplier = getQuotationSupplier(quotation);
                const items = Array.isArray(quotation.items)
                  ? quotation.items
                  : [];
                const subtotal = getQuotationSubtotal(quotation);

                return (
                  <>
                    <section className="nova-quotes-preview-section">
                      <h4>{t.supplierDetails}</h4>
                      <div className="nova-quotes-preview-grid">
                        <div className="nova-quotes-preview-field">
                          <div className="nova-quotes-preview-label">
                            {t.supplier}
                          </div>
                          <div className="nova-quotes-preview-value">
                            {displayValue(supplier?.name, t.notAvailable)}
                          </div>
                        </div>
                        <div className="nova-quotes-preview-field">
                          <div className="nova-quotes-preview-label">
                            {t.quotationNo}
                          </div>
                          <div className="nova-quotes-preview-value">
                            {displayValue(quotation.quotation_number)}
                          </div>
                        </div>
                      </div>
                    </section>

                    <section className="nova-quotes-preview-section">
                      <h4>{t.quotationDetails}</h4>
                      <div className="nova-quotes-preview-grid">
                        <div className="nova-quotes-preview-field">
                          <div className="nova-quotes-preview-label">
                            {t.received}
                          </div>
                          <div className="nova-quotes-preview-value">
                            {formatDate(quotation.received_at, language)}
                          </div>
                        </div>
                        <div className="nova-quotes-preview-field">
                          <div className="nova-quotes-preview-label">
                            {t.deliveryDays}
                          </div>
                          <div className="nova-quotes-preview-value">
                            {displayValue(quotation.delivery_days)}
                          </div>
                        </div>
                        <div className="nova-quotes-preview-field">
                          <div className="nova-quotes-preview-label">
                            {t.validityLabel}
                          </div>
                          <div className="nova-quotes-preview-value">
                            {formatDate(quotation.validity_until, language)}
                          </div>
                        </div>
                        <div className="nova-quotes-preview-field">
                          <div className="nova-quotes-preview-label">
                            {t.currency}
                          </div>
                          <div className="nova-quotes-preview-value">
                            {displayValue(quotation.currency)}
                          </div>
                        </div>
                        <div className="nova-quotes-preview-field">
                          <div className="nova-quotes-preview-label">
                            {t.paymentTerms}
                          </div>
                          <div className="nova-quotes-preview-value">
                            {displayValue(
                              quotation.payment_terms,
                              t.notAvailable
                            )}
                          </div>
                        </div>
                        <div className="nova-quotes-preview-field">
                          <div className="nova-quotes-preview-label">
                            {t.deliveryTerms}
                          </div>
                          <div className="nova-quotes-preview-value">
                            {displayValue(
                              quotation.delivery_terms,
                              t.notAvailable
                            )}
                          </div>
                        </div>
                        <div className="nova-quotes-preview-field" style={{ gridColumn: "1 / -1" }}>
                          <div className="nova-quotes-preview-label">
                            {t.notes}
                          </div>
                          <div className="nova-quotes-preview-value">
                            {displayValue(
                              quotation.supplier_notes,
                              t.notAvailable
                            )}
                          </div>
                        </div>
                      </div>
                    </section>

                    <section className="nova-quotes-preview-section">
                      <h4>{t.items}</h4>
                      {items.length === 0 ? (
                        <p>{t.noItems}</p>
                      ) : (
                        <div className="nova-quotes-preview-table-wrap">
                          <table className="nova-quotes-preview-table">
                            <thead>
                              <tr>
                                <th>{t.item}</th>
                                <th>{t.quantity}</th>
                                <th>{t.unit}</th>
                                <th>{t.unitPrice}</th>
                                <th>{t.lineTotal}</th>
                              </tr>
                            </thead>
                            <tbody>
                              {items.map((item) => (
                                <tr key={item.id}>
                                  <td>
                                    <strong>
                                      {displayValue(
                                        item.quoted_description ||
                                          item.rfq_item_id
                                      )}
                                    </strong>
                                    {item.quoted_specification && (
                                      <p>{item.quoted_specification}</p>
                                    )}
                                  </td>
                                  <td>{displayValue(item.quantity)}</td>
                                  <td>{displayValue(item.unit)}</td>
                                  <td>
                                    {numberValue(item.unit_price).toFixed(2)}
                                  </td>
                                  <td>
                                    {numberValue(
                                      item.line_total ??
                                        numberValue(item.quantity) *
                                          numberValue(item.unit_price)
                                    ).toFixed(2)}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </section>

                    <section className="nova-quotes-preview-section">
                      <h4>{t.financialDetails}</h4>
                      <div className="nova-quotes-preview-grid">
                        <div className="nova-quotes-preview-field">
                          <div className="nova-quotes-preview-label">
                            {t.subtotal}
                          </div>
                          <div className="nova-quotes-preview-value">
                            {subtotal.toFixed(2)} {quotation.currency}
                          </div>
                        </div>
                        <div className="nova-quotes-preview-field">
                          <div className="nova-quotes-preview-label">
                            {t.tax}
                          </div>
                          <div className="nova-quotes-preview-value">
                            {numberValue(quotation.tax_amount).toFixed(2)}{" "}
                            {quotation.currency}
                          </div>
                        </div>
                        <div className="nova-quotes-preview-field">
                          <div className="nova-quotes-preview-label">
                            {t.discount}
                          </div>
                          <div className="nova-quotes-preview-value">
                            {numberValue(quotation.discount_amount).toFixed(2)}{" "}
                            {quotation.currency}
                          </div>
                        </div>
                        <div className="nova-quotes-preview-field">
                          <div className="nova-quotes-preview-label">
                            {t.total}
                          </div>
                          <div className="nova-quotes-preview-value">
                            <strong>
                              {numberValue(quotation.total_amount).toFixed(2)}{" "}
                              {quotation.currency}
                            </strong>
                          </div>
                        </div>
                      </div>
                    </section>
                  </>
                );
              })()}
            </div>

            <div className="nova-quotes-preview-footer">
              <button
                type="button"
                className="nova-quotes-btn"
                onClick={() => setPreviewQuotation(null)}
              >
                {t.close}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
