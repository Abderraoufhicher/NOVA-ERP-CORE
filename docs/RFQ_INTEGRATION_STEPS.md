# خطوات دمج الإرسال التلقائي للـ RFQ (Brevo fallback + إصلاح 401)

هذا الدليل يكمل `docs/RFQ_AUTO_SEND_FIX.md`. الملف الجديد
`app/procurement/email_fallback.py` جاهز على فرع `nova-repair` ويوفر
`send_rfq_email()` الذي يختار Outlook أولًا ثم يتراجع إلى Brevo تلقائيًا.
يبقى دمج سطرين فقط في الملفات الموجودة.

## 1) ربط `send_rfq_email` بمسار إصدار الـ RFQ

في `app/procurement/rfq_router.py` — أضف إلى قسم الاستيراد:

```python
from app.procurement.email_fallback import available_channels, send_rfq_email
```

ثم داخل دالة إصدار الـ RFQ (التي تمرّ على الدعوات وتستدعي
`send_outlook_rfq` / `send_whatsapp_rfq`)، استبدل استدعاء Outlook المباشر بـ:

```python
message_id = send_rfq_email(
    recipient=recipient_email,
    subject=rfq_subject,
    body=rfq_body,
)
log.message_id = message_id   # أو "brevo-accepted"
log.sent_at = utc_now()
log.status = "sent"
```

مع الاحتفاظ بالمنطق الحالي: عند فشل الإرسال تُسجَّل
`log.status = "failed"` و `log.error_summary = str(exc)` في
`RFQCommunicationLog` كما هو موجود أصلًا (لم يُغيَّر).

> ملاحظة: لم يُعد كتابة `rfq_router.py` بالكامل هنا تعمّدًا — تعديل
> ملف موجود يتطلب النص الكامل حرفيًا، والسطران أعلاه يكفيان تمامًا
> لتفعيل الإرسال التلقائي عبر Brevo دون أي تغيير آخر.

## 2) تفعيل القناة على Render (بدون كود)

لوحة Render → خدمة `nova-api` → Environment:

```
BREVO_API_KEY=xkeysib-...
SMTP_FROM_EMAIL=procurement@yourdomain.com
SMTP_FROM_NAME=NOVA Platform
```

ثم **Deploy**. للتحقق:

```bash
curl https://nova-api-xpv0.onrender.com/procurement/companies/{company_id}/integration-readiness \
  -H "Authorization: Bearer <JWT>"
```

يجب أن تعود `"brevo": {"configured": true}` بعد الدمج (أو القناة
المفضلة لديك: outlook/whatsapp).

## 3) إصلاح خطأ 401 في الواجهة (sessionStorage → localStorage)

في `frontend/src/services/api.js` — ثلاث تغييرات حرفية فقط:

```js
// قبل
export function getToken() {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function saveToken(token) {
  sessionStorage.setItem(TOKEN_KEY, token);
}

export function clearToken() {
  sessionStorage.removeItem(TOKEN_KEY);
}

// بعد
export function getToken() {
  return localStorage.getItem(TOKEN_KEY);
}

export function saveToken(token) {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY);
}
```

هذا يجعل الجلسة تنجو من إغلاق التبويب وينهي أخطاء
"Could not validate credentials (HTTP 401)" عند إنشاء/إصدار RFQ.

## 4) التحقق النهائي

1. أنشئ RFQ جديد بوضع `agent` مع مورد له بريد صحيح → اضغط **Issue**
2. افتح **Communications** في صفحة الـ RFQ → سجل إرسال `sent_at` لكل مورد
3. صندوق المورد يستقبل الإيميل من عنوان `SMTP_FROM_EMAIL`

(اختياري) عرض حالة الجاهزية في نموذج إنشاء RFQ: استدعِ
`GET /procurement/companies/{id}/integration-readiness` وأظهر
شارة "الإرسال التلقائي جاهز" قبل زر Issue.
