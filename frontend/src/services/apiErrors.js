// Distinct, honest API error messages. A browser-blocked response (e.g. the
// API's CORS allowlist missing this origin) surfaces as a network TypeError
// even though the server answered — never report that as "no internet" only.
export function apiErrorMessage({ status = null, detail = null, kind = null } = {}) {
  if (kind === "timeout") {
    return "NOVA server is taking too long to respond (it may be waking up). Please try again. / يستغرق خادم NOVA وقتًا طويلًا (ربما يستيقظ الآن)، حاول مجددًا.";
  }
  if (kind === "network") {
    return "Could not reach the NOVA API from this page (network failure or the API does not allow this site's origin / CORS). This is a server configuration issue, not your credentials. / تعذر الوصول إلى واجهة NOVA من هذه الصفحة (فشل شبكة أو أن الخادم لا يسمح بأصل هذا الموقع CORS) — هذه مشكلة إعداد خادم وليست بيانات دخولك.";
  }
  if (status === 401) {
    return detail && typeof detail === "string"
      ? `${detail} / البريد الإلكتروني أو كلمة المرور غير صحيحة.`
      : "Incorrect email or password. / البريد الإلكتروني أو كلمة المرور غير صحيحة.";
  }
  if (status === 403) {
    return "Access denied by the server (403). / رفض الخادم الوصول (403).";
  }
  if (status === 503) {
    return "The service is waking up or temporarily unavailable (503), try again in a minute. / الخدمة تستيقظ أو غير متاحة مؤقتًا (503)، حاول بعد دقيقة.";
  }
  if (status >= 500) {
    return `NOVA server error (${status}). Please try again later. / خطأ في خادم NOVA (${status})، حاول لاحقًا.`;
  }
  return null; // caller falls back to formatted detail
}
