# دليل إطلاق NOVA ERP — واجهة ثابتة + استضافة مستقلة

الحالة: جاهز للإطلاق بموافقة المالك. لم يُنشر شيء على الإنتاج.
الفرع: `fix/login-direct-api-static-hosting-20261214`

## 1) استيراد Bundle والدفع وفتح PR
```bash
git clone nova-erp-login-fix-<commit>.bundle nova-erp
cd nova-erp
git checkout fix/login-direct-api-static-hosting-20261214
git remote add origin https://github.com/Abderraoufhicher/NOVA-ERP-CORE.git
git push -u origin fix/login-direct-api-static-hosting-20261214
```
⚠️ تحذير تاريخ: هذا الفرع لا يشارك `main` قاعدة دمج (تاريخان غير مرتبطين).
فتح PR إلى `main` مباشرة سيعرض فرقًا مضللًا ضخمًا. قرّر أولًا: قاعدة PR بديلة،
أو تطعيم/إعادة بناء تاريخ في خطوة مراجعة مستقلة، مع إعادة تشغيل الاختبارات كاملة.
نص PR جاهز في `verification-evidence-login-fix/PR-BODY.md`.

## 2) الواجهة على Cloudflare Pages (ثابت فقط، صفر Functions)
- إعدادات البناء: Root `frontend`، Build `npm ci && npm run build`، Output `dist`.
- لا يوجد `frontend/functions/` — لا استهلاك كوتا Workers/Functions؛ الملفات الثابتة مجانية.
- متغير بيئة Pages (Production): `VITE_API_BASE_URL=https://<api-domain>`
  (انظر `frontend/.env.production.example`) ثم إعادة نشر.
- أو ارفع مجلد `dist` الجاهز من حزمة التسليم مباشرة (Direct Upload) للمعاينة.
- `_redirects` و`_headers` داخل `frontend/public/` يصلان إلى `dist` تلقائيًا.

## 3) API وقاعدة البيانات مستقلًا ومجانًا (VPS — Oracle Always Free موصى به)
```bash
cp deploy/self-hosted/.env.example deploy/self-hosted/.env && chmod 600 deploy/self-hosted/.env
# املأ الأسرار في الملف فقط (لا في المحادثة): POSTGRES_PASSWORD, SECRET_KEY,
# BACKUP_AGE_RECIPIENT, CORS_ORIGINS, FRONTEND_BASE_URL, NOVA_PLATFORM_OWNER_EMAIL
docker compose --env-file deploy/self-hosted/.env -f deploy/self-hosted/compose.yaml up -d --build
docker compose --env-file deploy/self-hosted/.env -f deploy/self-hosted/compose.yaml ps
```
- الحزمة: PostgreSQL 16 + FastAPI + Nginx واجهة + نسخ احتياطي مشفر age يوميًا؛
  قاعدة البيانات والـAPI غير معروضين للإنترنت، الواجهة على `127.0.0.1:8080`.
- TLS: عدّل النطاق في `deploy/self-hosted/Caddyfile` وشغّل Caddy على المضيف
  (شهادات Let's Encrypt تلقائية) مع توجيه DNS إلى الخادم.
- دور قاعدة التطبيق: طبّق `deploy/self-hosted/db-app-role.sql`
  (NOSUPERUSER/NOBYPASSRLS) واضبط `DATABASE_URL` و`NOVA_APP_DB_ROLE=nova_app`
  حتى يعمل RLS Fail-Closed فعليًا.
- الترحيلات: صورة API تنفّذ `alembic upgrade head` عند الإقلاع. للإنتاج يُفضّل
  خطوة صريحة في نافذة صيانة قبل فتح الحركة:
  `docker compose ... run --rm api alembic upgrade head` ثم التحقق من `alembic current`.
- CORS: `CORS_ORIGINS=https://nova-erp-core.pages.dev` ونطاقات Preview الدقيقة
  عبر `CORS_ALLOWED_ORIGIN_REGEX`؛ لا Wildcard مع Credentials.
- بديل أخف إدارة (بعيوب): API على Render + قاعدة Neon — نوم Render Free بعد
  15 دقيقة، وقاعدة Render Free تنتهي بعد 30 يومًا فلا تستخدمها للإنتاج.
  التفاصيل في `docs/STATIC-HOSTING-AND-FREE-API.md`.

## 4) قائمة تحقق قبل تحويل أي مستخدم
- [ ] دخول مالك المنصة + MFA إعداد/تحدي/تحقق على البيئة الجديدة
- [ ] شركتا اختبار: عزل متبادل 403، ولا وصول قبل قبول دعوة
- [ ] كل أقسام التنقل تظهر حسب الدور؛ فحص نقاط API الأساسية 200
- [ ] تشخيصات RLS: 177 جدولًا ENABLE+FORCE، رأس الترحيل `cs20261213a`
- [ ] نسخة احتياطية مشفرة موجودة ومجرّبة الاستعادة في بيئة معزولة
- [ ] لا أسرار في Git؛ `.env` بصلاحية 600 خارج المستودع

## 5) الرجوع
- الواجهة: إعادة نشر إصدار Pages السابق (يبقى متاحًا في لوحة Cloudflare).
- الخلفية: إيقاف الحزمة الجديدة وإعادة توجيه DNS/`VITE_API_BASE_URL` للقديم؛
  لا حذف لقاعدة البيانات ولا تراجع ترحيلات دون نسخة موثقة — يُفضّل الإصلاح الأمامي.
- لا تحويل مستخدمين ولا تغيير نطاق دون موافقة صريحة من المالك.
