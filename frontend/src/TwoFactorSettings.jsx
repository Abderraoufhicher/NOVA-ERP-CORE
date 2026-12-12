import { useEffect, useState } from "react";
import { ShieldCheck, LockKeyhole } from "lucide-react";
import { getMfaStatus, beginOptionalMfaSetup, verifyOptionalMfaSetup, regenerateMfaBackupCodes, disableMfa } from "./services/api";

const copy = {
  ar: { title: "المصادقة الثنائية", password: "كلمة المرور الحالية", enabled: "مفعّلة", required: "مطلوبة حسب صلاحيات الحساب", off: "غير مفعّلة — اختيارية", enable: "تفعيل المصادقة الثنائية", intro: "استخدم Google Authenticator أو Microsoft Authenticator.", key: "مفتاح الإعداد", code: "رمز التحقق من التطبيق", verify: "تأكيد التفعيل", saving: "جارٍ الحفظ...", backup: "احفظ رموز الاسترداد؛ ستظهر مرة واحدة فقط.", regenerate: "إنشاء رموز استرداد جديدة", disable: "إيقاف المصادقة الثنائية", disablePassword: "كلمة المرور الحالية", disableCode: "رمز المصادقة أو الاسترداد", disableHint: "أدخل رمز التطبيق المكوّن من 6 أرقام أو رمز استرداد (XXXX-XXXX-XXXX-XXXX).", recoveryPassword: "كلمة المرور الحالية", recoveryCode: "رمز المصادقة الحالي", remaining: "رموز متبقية", error: "تعذر تحميل إعدادات الأمان." },
  fr: { title: "Authentification à deux facteurs", password: "Mot de passe actuel", enabled: "Activée", required: "Obligatoire selon le rôle du compte", off: "Désactivée — facultative", enable: "Activer l’authentification à deux facteurs", intro: "Utilisez Google Authenticator ou Microsoft Authenticator.", key: "Clé de configuration", code: "Code de l’application", verify: "Confirmer l’activation", saving: "Enregistrement…", backup: "Conservez les codes de secours ; ils ne seront affichés qu’une seule fois.", regenerate: "Générer de nouveaux codes de secours", disable: "Désactiver l’authentification à deux facteurs", disablePassword: "Mot de passe actuel", disableCode: "Code d’authentification ou de secours", disableHint: "Saisissez le code à 6 chiffres de l’application ou un code de secours (XXXX-XXXX-XXXX-XXXX).", recoveryPassword: "Mot de passe actuel", recoveryCode: "Code actuel de l’application", remaining: "Codes restants", error: "Impossible de charger les paramètres de sécurité." },
  en: { title: "Two-factor authentication", password: "Current password", enabled: "Enabled", required: "Required for this account role", off: "Not enabled — optional", enable: "Enable two-factor authentication", intro: "Use Google Authenticator or Microsoft Authenticator.", key: "Setup key", code: "Authenticator code", verify: "Confirm activation", saving: "Saving…", backup: "Save these recovery codes; they are shown only once.", regenerate: "Generate new recovery codes", disable: "Disable two-factor authentication", disablePassword: "Current password", disableCode: "Authenticator or recovery code", disableHint: "Enter the 6-digit authenticator code or a recovery code (XXXX-XXXX-XXXX-XXXX).", recoveryPassword: "Current password", recoveryCode: "Current authenticator code", remaining: "Codes remaining", error: "Could not load security settings." },
};

export default function TwoFactorSettings({ language = "en" }) {
  const t = copy[language] || copy.en;
  const [status, setStatus] = useState(null);
  const [secret, setSecret] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [backup, setBackup] = useState([]);
  const [recoveryPassword, setRecoveryPassword] = useState("");
  const [recoveryCode, setRecoveryCode] = useState("");
  const [disablePassword, setDisablePassword] = useState("");
  const [disableCode, setDisableCode] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function refresh() {
    try { setStatus(await getMfaStatus()); } catch { setError(t.error); }
  }
  useEffect(() => { refresh(); }, []);

  async function start() {
    setLoading(true); setError("");
    try { const result = await beginOptionalMfaSetup(password); setSecret(result.secret || ""); setPassword(""); }
    catch (e) { setError(e.message || t.error); }
    finally { setLoading(false); }
  }
  async function confirm() {
    if (!/^\d{6}$/.test(code.trim())) return;
    setLoading(true); setError("");
    try {
      const result = await verifyOptionalMfaSetup(code.trim());
      setBackup(result.backup_codes || []); setSecret(""); setCode("");
      await refresh();
    } catch (e) { setError(e.message || t.error); }
    finally { setLoading(false); }
  }


  // Accept 6-digit TOTP, legacy 10-hex recovery codes, and new 16-char
  // recovery codes (grouped XXXX-XXXX-XXXX-XXXX or ungrouped, any case).
  // The server normalizes hyphens/spaces/case and enforces single use.
  const normalizedDisableCode = disableCode.trim().replace(/[\s-]/g, "").toUpperCase();
  const validDisableCode = /^([0-9]{6}|[A-F0-9]{10}|[ABCDEFGHJKMNPQRSTVWXYZ23456789]{16})$/.test(normalizedDisableCode);

  async function disable() {
    if (!disablePassword || !validDisableCode) return;
    setLoading(true); setError("");
    try {
      await disableMfa(disablePassword, disableCode.trim());
      setDisablePassword(""); setDisableCode(""); setBackup([]);
      await refresh();
    } catch (e) { setError(e.message || t.error); }
    finally { setLoading(false); }
  }

  async function regenerate() {
    if (!recoveryPassword || !/^\d{6}$/.test(recoveryCode.trim())) return;
    setLoading(true); setError("");
    try {
      const result = await regenerateMfaBackupCodes(recoveryPassword, recoveryCode.trim());
      setBackup(result.backup_codes || []);
      setRecoveryPassword(""); setRecoveryCode("");
      await refresh();
    } catch (e) { setError(e.message || t.error); }
    finally { setLoading(false); }
  }

  return <details style={{padding:"8px 9px",borderBottom:"1px solid var(--border)",marginBottom:7}}>
    <summary style={{cursor:"pointer",display:"flex",alignItems:"center",gap:9,fontSize:12,fontWeight:700,color:"var(--text)"}}><ShieldCheck size={16}/>{t.title}</summary>
    <div style={{display:"grid",gap:9,paddingTop:10,fontSize:11,color:"var(--muted)"}}>
      {status && <div>{status.enabled ? t.enabled : status.required ? t.required : t.off}{status.enabled ? ` · ${t.remaining}: ${status.backup_codes_remaining ?? 0}` : ""}</div>}
      {error && <div style={{color:"var(--danger)"}}>{error}</div>}
      {!status?.enabled && !status?.required && !secret && !backup.length && <><label>{t.password}</label><input type="password" autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)} style={{width:"100%",padding:10,border:"1px solid var(--border)",borderRadius:8,background:"var(--surface)",color:"var(--text)"}}/><button type="button" className="nova-menu-action" disabled={loading || !password} onClick={start}><LockKeyhole size={15}/>{loading ? t.saving : t.enable}</button></>}
      {secret && <>
        <span>{t.intro}</span><strong>{t.key}</strong>
        <code style={{padding:9,borderRadius:8,background:"var(--surface-2)",overflowWrap:"anywhere",color:"var(--text)"}}>{secret}</code>
        <input aria-label={t.code} value={code} onChange={e=>setCode(e.target.value.replace(/[^0-9]/g,"").slice(0,6))} inputMode="numeric" autoComplete="one-time-code" placeholder="000000" style={{width:"100%",padding:10,border:"1px solid var(--border)",borderRadius:8,background:"var(--surface)",color:"var(--text)"}} />
        <button type="button" className="nova-menu-action" disabled={loading || code.length!==6} onClick={confirm}>{loading ? t.saving : t.verify}</button>
      </>}
      {status?.enabled && <>
        <label>{t.disablePassword}</label>
        <input type="password" autoComplete="current-password" value={disablePassword} onChange={e=>setDisablePassword(e.target.value)} style={{width:"100%",padding:10,border:"1px solid var(--border)",borderRadius:8,background:"var(--surface)",color:"var(--text)"}}/>
        <label>{t.disableCode}</label>
        <input value={disableCode} onChange={e=>setDisableCode(e.target.value.replace(/[^0-9a-zA-Z\s-]/g,"").slice(0,32))} maxLength={32} autoComplete="one-time-code" placeholder="000000 / XXXX-XXXX-XXXX-XXXX" style={{width:"100%",padding:10,border:"1px solid var(--border)",borderRadius:8,background:"var(--surface)",color:"var(--text)"}}/>
        <span>{t.disableHint}</span>
        <button type="button" className="nova-menu-action" disabled={loading || !disablePassword || !validDisableCode} onClick={disable}>{loading ? t.saving : t.disable}</button>
      </>}
      {status?.enabled && !backup.length && <>
        <label>{t.recoveryPassword}</label>
        <input type="password" autoComplete="current-password" value={recoveryPassword} onChange={e=>setRecoveryPassword(e.target.value)} style={{width:"100%",padding:10,border:"1px solid var(--border)",borderRadius:8,background:"var(--surface)",color:"var(--text)"}}/>
        <label>{t.recoveryCode}</label>
        <input value={recoveryCode} onChange={e=>setRecoveryCode(e.target.value.replace(/[^0-9]/g,"").slice(0,6))} inputMode="numeric" autoComplete="one-time-code" placeholder="000000" style={{width:"100%",padding:10,border:"1px solid var(--border)",borderRadius:8,background:"var(--surface)",color:"var(--text)"}}/>
        <button type="button" className="nova-menu-action" disabled={loading || !recoveryPassword || recoveryCode.length!==6} onClick={regenerate}>{loading ? t.saving : t.regenerate}</button>
      </>}
      {!!backup.length && <>
        <strong>{t.backup}</strong>
        <div style={{display:"grid",gridTemplateColumns:"repeat(2,minmax(0,1fr))",gap:5}}>{backup.map(x=><code key={x} style={{padding:7,borderRadius:6,background:"var(--surface-2)",color:"var(--text)",textAlign:"center"}}>{x}</code>)}</div>
        <button type="button" className="nova-menu-action" onClick={()=>setBackup([])}>OK</button>
      </>}
    </div>
  </details>;
}
