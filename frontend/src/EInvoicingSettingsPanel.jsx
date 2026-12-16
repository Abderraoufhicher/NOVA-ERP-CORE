import { useCallback, useEffect, useState } from "react";
import { getEInvoicingProviders, getEInvoicingSettings, updateEInvoicingSettings } from "./services/api";

export default function EInvoicingSettingsPanel({ company, language = "en", canManage = false }) {
  const ar = language === "ar";
  const fr = language === "fr";
  const tr = (a, f, e) => ar ? a : fr ? f : e;
  const [settings, setSettings] = useState(null);
  const [providers, setProviders] = useState([]);
  const [providerSearch, setProviderSearch] = useState("");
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

  const visibleProviders = providers.filter(provider => {
    const query = providerSearch.trim().toLowerCase();
    return !query || [provider.display_name, provider.provider_code, provider.accreditation_number]
      .some(value => String(value || "").toLowerCase().includes(query));
  });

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
      {!canManage && <p style={{color:"var(--muted)",fontSize:12}}>{tr("تحتاج إلى صلاحية مدير الشركة أو مدير المالية لتغيير هذا الإعداد.","Un rôle d’administrateur de l’entreprise ou de responsable financier est requis pour modifier ce paramètre.","Company administrator or finance manager permission is required to change this setting.")}</p>}
      <form onSubmit={save} style={{display:"grid",gap:10}}>
        <label style={{display:"flex",gap:10,alignItems:"center",fontWeight:600,fontSize:13}}>
          <input type="checkbox" checked={form.e_invoicing_enabled} disabled={!canManage || busy} onChange={e=>setForm(v=>({...v,e_invoicing_enabled:e.target.checked}))}/>
          {tr("تفعيل الفوترة الإلكترونية","Activer la facturation électronique","Enable electronic invoicing")}
        </label>
        <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(180px,1fr))",gap:9}}>
          <label style={{display:"grid",gap:5,fontSize:12}}>{tr("الدولة","Pays","Country")}
            <input value={form.country_code} maxLength={2} readOnly disabled={!canManage || busy}/>
          </label>
          <label style={{display:"grid",gap:5,fontSize:12}}>{tr("المعيار","Norme","Standard")}
            <select value={form.standard_code} disabled={!canManage || busy} onChange={e=>setForm(v=>({...v,standard_code:e.target.value}))}><option value="">{tr("اختر المعيار","Choisir la norme","Choose a standard")}</option><option value="UAE_PINT_AE">UAE PINT AE</option></select>
          </label>
          <label style={{display:"grid",gap:5,fontSize:12}}>{tr("رمز مزود الخدمة ASP","Code du prestataire ASP","ASP provider code")}
            <input value={providerSearch} disabled={!canManage || busy} placeholder={tr("ابحث بالاسم أو رقم الاعتماد","Rechercher par nom ou numéro d’accréditation","Search by name or accreditation number")} onChange={e=>setProviderSearch(e.target.value)}/><select value={form.provider_code} disabled={!canManage || busy || Boolean(settings?.provider_change_locked)} onChange={e=>setForm(v=>({...v,provider_code:e.target.value}))}><option value="">{tr("اختر مزوداً معتمداً","Choisir un prestataire agréé","Choose an accredited provider")}</option>{visibleProviders.map(p=><option key={p.provider_code} value={p.provider_code}>{p.display_name} · {p.accreditation_number || p.provider_code}</option>)}</select><small style={{color:"var(--muted)"}}>{tr("المزودون المعتمدون المتاحون: ","Prestataires agréés disponibles : ","Available accredited providers: ")}{providers.length}</small>
          </label>
          <label style={{display:"grid",gap:5,fontSize:12}}>{tr("بيئة التشغيل","Environnement","Environment")}
            <select value={form.environment} disabled={!canManage || busy} onChange={e=>setForm(v=>({...v,environment:e.target.value}))}>
              <option value="sandbox">Sandbox</option><option value="production" disabled>Production — {tr("غير متاح حتى اكتمال التكامل","Indisponible avant l’intégration","Unavailable until integration")}</option>
            </select>
          </label>
        </div>
        {settings?.provider_change_locked && <p style={{margin:0,color:"var(--muted)",fontSize:11,lineHeight:1.5}}>{tr("تم قفل مزود الشركة بعد أول تفعيل. لا يمكن تغييره حتى توفر NOVA مسار ترحيل وتسوية معتمداً؛ إيقاف الوضع لا يزيل القفل.","Le prestataire est verrouillé après la première activation. Il ne peut être modifié avant la mise en place d’une migration et d’un rapprochement contrôlés dans NOVA ; la désactivation ne retire pas ce verrou.","The company ASP is locked after first activation. It cannot be changed until NOVA provides a controlled migration and reconciliation workflow; disabling the mode does not unlock it.")}</p>}
        {providers.find(p => p.provider_code === form.provider_code) && <div style={{display:"grid",gap:4,padding:10,border:"1px solid var(--border)",borderRadius:8,fontSize:12}}><strong>{providers.find(p => p.provider_code === form.provider_code).display_name}</strong>{providers.find(p => p.provider_code === form.provider_code).accreditation_number && <span>{tr("رقم الاعتماد: ","N° d’accréditation : ","Accreditation no.: ")}{providers.find(p => p.provider_code === form.provider_code).accreditation_number}</span>}{providers.find(p => p.provider_code === form.provider_code).website_url && <a href={providers.find(p => p.provider_code === form.provider_code).website_url} target="_blank" rel="noreferrer">{providers.find(p => p.provider_code === form.provider_code).website_url}</a>}{providers.find(p => p.provider_code === form.provider_code).contact_email && <span>{providers.find(p => p.provider_code === form.provider_code).contact_email}</span>}{providers.find(p => p.provider_code === form.provider_code).contact_phone && <span>{providers.find(p => p.provider_code === form.provider_code).contact_phone}</span>}{providers.find(p => p.provider_code === form.provider_code).last_verified_at && <span>{tr("آخر تحقق: ","Dernière vérification : ","Last verified: ")}{new Date(providers.find(p => p.provider_code === form.provider_code).last_verified_at).toLocaleDateString()}</span>}{providers.find(p => p.provider_code === form.provider_code).official_source_url && <a href={providers.find(p => p.provider_code === form.provider_code).official_source_url} target="_blank" rel="noreferrer">{tr("المصدر الرسمي للاعتماد","Source officielle d’accréditation","Official accreditation source")}</a>}</div>}
        {providers.length === 0 && <p style={{margin:0,color:"var(--muted)",fontSize:12,lineHeight:1.6}}>{tr("لا توجد حالياً مزودات معتمدة ومفعلة في دليل NOVA لهذه الدولة. لن نقبل رمز مزود يدوي غير موثق. سيتم تحديث الدليل بعد التحقق من المصدر الرسمي.","Aucun prestataire agréé et activé n’est actuellement disponible dans le répertoire NOVA pour ce pays. Les codes saisis manuellement ne sont pas acceptés.","No currently verified and enabled ASPs are available in NOVA's directory for this country. Unverified manual provider codes are not accepted.")}</p>}
        <p style={{margin:0,color:"var(--muted)",fontSize:11,lineHeight:1.5}}>{tr("الإنتاج غير متاح حالياً. لن يُفتح حتى ربط موصل ASP حقيقي وتخزين بيانات اعتماد الشركة بشكل آمن واجتياز اختبار الاتصال والتحقق الشامل.","La production reste indisponible jusqu’à l’intégration d’un véritable connecteur ASP, au stockage sécurisé des identifiants de l’entreprise et à la réussite des tests de connexion et de conformité.","Production remains unavailable until a real ASP connector, secure company credentials, and successful connectivity and end-to-end verification are in place.")}</p>
        {settings?.e_invoicing_enabled && (
          <p role="status" style={{margin:0,padding:10,borderRadius:8,background:"var(--surface-2)",fontSize:12,lineHeight:1.6}}>
            {settings?.adapter_available ? tr("موصل NOVA لهذا المزود متاح، لكن الاتصال الخاص بالشركة لم يُعتمد بعد. يلزم إعداد آمن للاعتمادات واجتياز فحص الاتصال قبل تشغيل القناة.","Le connecteur NOVA est disponible, mais la connexion propre à l’entreprise n’est pas encore vérifiée. Des identifiants sécurisés et un contrôle de connexion réussi sont requis.","NOVA has an adapter for this provider, but this company connection is not verified yet. Secure credentials and a successful health check are required.") : tr("تم حفظ اختيار الشركة، لكن موصل NOVA لهذا المزود لم يُنفذ بعد. سيمنع النظام الإصدار الإلكتروني وملفات PDF البديلة حتى اكتمال التكامل.","Le choix du prestataire est enregistré, mais le connecteur NOVA n’est pas encore implémenté. L’émission électronique et le PDF de remplacement restent bloqués jusqu’à l’intégration.","The company selection is saved, but NOVA does not yet have an adapter for this provider. Electronic issuance and PDF-only fallback remain blocked until integration is implemented.")}
          </p>
        )}
        {error && <p role="alert" style={{margin:0,color:"var(--danger)"}}>{error}</p>}
        {notice && <p role="status" style={{margin:0,color:"var(--success)"}}>{notice}</p>}
        {canManage && <button type="submit" disabled={busy}>{busy ? tr("جارٍ الحفظ…","Enregistrement…","Saving…") : tr("حفظ إعدادات الفوترة","Enregistrer les paramètres","Save invoicing settings")}</button>}
      </form>
    </section>
  );
}
