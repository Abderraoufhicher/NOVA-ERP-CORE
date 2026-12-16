import { useCallback, useEffect, useState } from "react";
import { getEInvoicingProviders, getEInvoicingSettings, updateEInvoicingSettings } from "./services/api";

export default function EInvoicingSettingsPanel({ company, language = "en", canManage = false }) {
  const ar = language === "ar";
  const fr = language === "fr";
  const tr = (a, f, e) => ar ? a : fr ? f : e;
  const [settings, setSettings] = useState(null);
  const [providers, setProviders] = useState([]);
  const [form, setForm] = useState({
    e_invoicing_enabled: false,
    country_code: company?.country || "AE",
    standard_code: "",
    provider_code: "",
    environment: "sandbox",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    if (!company?.id) return;
    setError("");
    const [result, providerResult] = await Promise.all([getEInvoicingSettings(company.id), getEInvoicingProviders(company.id)]);
    setSettings(result);
    setProviders(providerResult.providers || []);
    setForm({
      e_invoicing_enabled: Boolean(result.e_invoicing_enabled),
      country_code: result.country_code || company?.country || "AE",
      standard_code: result.standard_code || (result.country_code === "AE" ? "UAE_PINT_AE" : ""),
      provider_code: result.provider_code || "",
      environment: result.environment || "sandbox",
    });
  }, [company?.id, company?.country]);

  useEffect(() => { load().catch(e => setError(e.message)); }, [load]);

  async function save(event) {
    event.preventDefault();
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await updateEInvoicingSettings(company.id, {
        ...form,
        standard_code: form.standard_code.trim() || null,
        provider_code: form.provider_code.trim() || null,
      });
      setSettings(result);
      setForm(current => ({ ...current, ...result }));
      setNotice(tr("تم حفظ إعدادات الفوترة الإلكترونية.", "Paramètres de facturation électronique enregistrés.", "Electronic invoicing settings saved."));
    } catch (e) {
      setError(e.message || tr("تعذر حفظ الإعدادات.", "Impossible d’enregistrer les paramètres.", "Could not save settings."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section style={{display:"grid",gap:12,padding:16,border:"1px solid var(--border)",borderRadius:12,background:"var(--surface)"}}>
      <div>
        <h3 style={{margin:"0 0 5px",fontSize:16}}>{tr("إعدادات الفوترة الإلكترونية","Paramètres de facturation électronique","Electronic invoicing")}</h3>
        <p style={{margin:0,color:"var(--muted)",fontSize:12,lineHeight:1.6}}>
          {tr("اختر وضع الفوترة للشركة. الوضع القياسي يبقي دورة الفواتير والمحاسبة الحالية دون تغيير.","Choisissez le mode de facturation de l’entreprise. Le mode standard conserve le processus comptable actuel.","Choose the company's invoicing mode. Standard mode preserves the current invoice and accounting workflows.")}
        </p>
      </div>
      {!canManage && <p style={{color:"var(--muted)",fontSize:12}}>{tr("تحتاج إلى صلاحية مالك الشركة لتغيير هذا الإعداد.","Le rôle de propriétaire est requis pour modifier ce paramètre.","Company owner permission is required to change this setting.")}</p>}
      <form onSubmit={save} style={{display:"grid",gap:10}}>
        <label style={{display:"flex",gap:10,alignItems:"center",fontWeight:600,fontSize:13}}>
          <input type="checkbox" checked={form.e_invoicing_enabled} disabled={!canManage || busy} onChange={e=>setForm(v=>({...v,e_invoicing_enabled:e.target.checked}))}/>
          {tr("تفعيل الفوترة الإلكترونية","Activer la facturation électronique","Enable electronic invoicing")}
        </label>
        <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(180px,1fr))",gap:9}}>
          <label style={{display:"grid",gap:5,fontSize:12}}>{tr("الدولة","Pays","Country")}
            <input value={form.country_code} maxLength={2} disabled={!canManage || busy} onChange={e=>setForm(v=>({...v,country_code:e.target.value.toUpperCase()}))}/>
          </label>
          <label style={{display:"grid",gap:5,fontSize:12}}>{tr("المعيار","Norme","Standard")}
            <input value={form.standard_code} disabled={!canManage || busy} placeholder="UAE_PINT_AE" onChange={e=>setForm(v=>({...v,standard_code:e.target.value}))}/>
          </label>
          <label style={{display:"grid",gap:5,fontSize:12}}>{tr("رمز مزود الخدمة ASP","Code du prestataire ASP","ASP provider code")}
            <select value={form.provider_code} disabled={!canManage || busy} onChange={e=>setForm(v=>({...v,provider_code:e.target.value}))}><option value="">{tr("اختر مزوداً معتمداً","Choisir un prestataire agréé","Choose an accredited provider")}</option>{providers.map(p=><option key={p.provider_code} value={p.provider_code}>{p.display_name}</option>)}</select>
          </label>
          <label style={{display:"grid",gap:5,fontSize:12}}>{tr("بيئة التشغيل","Environnement","Environment")}
            <select value={form.environment} disabled={!canManage || busy} onChange={e=>setForm(v=>({...v,environment:e.target.value}))}>
              <option value="sandbox">Sandbox</option><option value="production">Production</option>
            </select>
          </label>
        </div>
        {providers.length === 0 && <p style={{margin:0,color:"var(--muted)",fontSize:12,lineHeight:1.6}}>{tr("لا توجد حالياً مزودات معتمدة ومفعلة في دليل NOVA لهذه الدولة. لن نقبل رمز مزود يدوي غير موثق. سيتم تحديث الدليل بعد التحقق من المصدر الرسمي.","Aucun prestataire agréé et activé n’est actuellement disponible dans le répertoire NOVA pour ce pays. Les codes saisis manuellement ne sont pas acceptés.","No currently verified and enabled ASPs are available in NOVA's directory for this country. Unverified manual provider codes are not accepted.")}</p>}
        {settings?.e_invoicing_enabled && (
          <p role="status" style={{margin:0,padding:10,borderRadius:8,background:"var(--surface-2)",fontSize:12,lineHeight:1.6}}>
            {tr("التفعيل محفوظ، لكن قناة الإرسال الإلكتروني لم تصبح جاهزة بعد. سيمنع النظام إصدار فاتورة مبيعات إلكترونية كفاتورة PDF عادية حتى ربط إضافة الدولة ومزود ASP فعلياً.","L’activation est enregistrée, mais le canal électronique n’est pas encore opérationnel. L’émission PDF standard sera bloquée jusqu’à l’intégration du plugin pays et du prestataire ASP.","The mode is saved, but the electronic transport is not operational yet. PDF-only sales issuance and PDF-only supplier invoice registration are blocked until the country plugin and ASP adapter are connected.")}
          </p>
        )}
        {error && <p role="alert" style={{margin:0,color:"var(--danger)"}}>{error}</p>}
        {notice && <p role="status" style={{margin:0,color:"var(--success)"}}>{notice}</p>}
        {canManage && <button type="submit" disabled={busy}>{busy ? tr("جارٍ الحفظ…","Enregistrement…","Saving…") : tr("حفظ إعدادات الفوترة","Enregistrer les paramètres","Save invoicing settings")}</button>}
      </form>
    </section>
  );
}
