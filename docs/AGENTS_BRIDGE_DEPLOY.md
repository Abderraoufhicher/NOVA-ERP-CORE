# ربط منصة NOVA بفريق الوكلاء الستة على Render — دليل التشغيل الفعلي

يحتوي مستودع `AbderraoufHicher/nova-procurement-agents` على Blueprint وخدمات النشر:
- **nova-agents-bridge**: جسر API محمي يستقبل مهام المنصة.
- **nova-agents-team**: عامل دائم يشغّل وكلاء uAgents الستة في Agentverse Mailbox.

## 1) نشر Blueprint
Render → New → Blueprint → `AbderraoufHicher/nova-procurement-agents`.
راجع التكلفة قبل Apply: ملف Blueprint يحدد خطة `starter` للخدمتين.

أضف متغيرات `sync: false` المطلوبة في Render فقط، ولا تضع الأسرار في GitHub أو المحادثة. يجب أن تتضمن البذور الستة الفريدة، عناوين Agentverse الستة، JWT المنصة، رمز الجسر، وأسرار الحسابات وبيانات الاختبار كما في `docs/DEPLOY_RENDER.md`.

## 2) الربط من جهة منصة NOVA
في خدمة `nova-api` → Environment:

```
PROCUREMENT_AGENT_GATEWAY_URL=https://<رابط nova-agents-bridge بعد النشر>
PROCUREMENT_AGENT_GATEWAY_TOKEN=<نفس قيمة NOVA_BRIDGE_API_TOKEN في الجسر>
```

ثم انشر خدمة nova-api.

## 3) التحقق النهائي
1. `GET https://<bridge>/health` → 200. المسار الفعلي في `agents/api_bridge.py` هو `/health` وليس `/api/health`.
2. تحقق من اتصال Backend بالجسر.
3. اختبر المهام الستة وتأكد من عودة الردود وحفظ تقارير الأحداث.
4. لا تعتبر نجاح CI أو Health Check وحده دليلاً على تشغيل الفريق كاملاً.

## الأمان
- `NOVA_BRIDGE_API_TOKEN` يساوي `PROCUREMENT_AGENT_GATEWAY_TOKEN` في nova-api.
- `NOVA_API_TOKEN` في الجسر JWT صالح لمستخدم عضو في شركة.
- لا تُرسل رسائل بريد حقيقية ولا تعتمد أوامر شراء تلقائياً أثناء الاختبارات.
