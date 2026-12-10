# RFQ الإرسال التلقائي — التشخيص وخطة الإصلاح (2026-12-03)

## 🔍 الأسباب الجذرية المؤكدة بقراءة الكود

### 1) الإرسال مشروط بتكوين غير مكتمل على Render (السبب الأهم)
`app/procurement/communications.py` → `integration_readiness()` يفحص ثلاث قنوات، وكلها تعود `configured: false` إن غابت متغيرات البيئة على Render:

- **Outlook (Microsoft Graph):** يتطلب `MS_GRAPH_TENANT_ID`, `MS_GRAPH_CLIENT_ID`, `MS_GRAPH_CLIENT_SECRET`, `MS_GRAPH_SENDER_EMAIL`
- **WhatsApp Cloud API:** يتطلب `WHATSAPP_CLOUD_API_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_RFQ_TEMPLATE_NAME`
- **بوابة الوكلاء:** يتطلب `PROCUREMENT_AGENT_GATEWAY_URL`, `PROCUREMENT_AGENT_GATEWAY_TOKEN`

إن لم تُضبط هذه المتغيرات، كل محاولة إرسال ترفع `DeliveryNotConfigured` ولا يُرسل شيء.

### 2) خدمة الإيميل الجاهزة غير مربوطة بقناة RFQ
`app/email_service.py` يوفر `send_email()` جاهزة عبر **Brevo** (`BREVO_API_KEY` + `SMTP_FROM_EMAIL`) وتُستخدم حاليًا للتحقق من الحساب واستعادة كلمة السر فقط — يمكن توصيلها بقناة RFQ كاحتياط فوري دون أي تكامل خارجي.

### 3) انتهاء الجلسة (401) قبل وصول الطلب لمنطق الإرسال
الواجهة تخزن توكن JWT في `sessionStorage` فينتهي/يُفقد، فيفشل إنشاء/إصدار RFQ بخطأ 401 كما في لقطة الشاشة.

## ✅ خطة الإصلاح

### فوري (بدون كود)
1. على لوحة Render → خدمة `nova-api` → Environment، أضف متغيرات قناة واحدة على الأقل (الأسهل: Brevo):
   - `BREVO_API_KEY`، `SMTP_FROM_EMAIL`، `SMTP_FROM_NAME`
   - أو MS Graph الأربعة أعلاه لإرسال Outlook رسمي
2. أعد النشر (Deploy) ثم اختبر `GET /procurement/companies/{company_id}/integration-readiness` — يجب أن تعود القناة `configured: true`
3. عند إنشاء RFQ اختر **workflow_mode = agent** ليُستدعى الإرسال/فريق الوكلاء تلقائيًا عند الإصدار

### كودي (خطوة تالية على فرع nova-repair)
- توصيل `send_email` (Brevo) كمسار احتياطي داخل مسار الإصدار عند عدم تكوين MS Graph/WhatsApp، مع تسجيل كل محاولة في `RFQCommunicationLog` (`status`, `error_summary`, `sent_at`)
- تحسين الواجهة: نقل التوكن إلى `localStorage` + تجديد تلقائي لمعالجة 401
- إظهار حالة `integration-readiness` داخل نموذج إنشاء RFQ حتى يعرف المستخدم أن الإرسال التلقائي جاهز قبل الإصدار

## 🧪 التحقق
1. أضف المتغيرات في Render → Deploy
2. أنشئ RFQ جديد بوضع agent مع مورد له بريد صحيح → اضغط Issue
3. افتح Communications في صفحة الـ RFQ → يجب رؤية سجل إرسال بـ `sent_at` لكل مورد
