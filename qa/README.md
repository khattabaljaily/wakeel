# سكربتات اختبار إنجاز الشامل لوكيل (2026-12-03)

تعمل على نسخة معزولة فقط: `/tmp/wk_kt/src` (من `git archive`) وقاعدة MySQL `kt_wakeel_live`، ولا تلمس قاعدة التطوير ولا الإنتاج. كلمات المرور وهمية.
التقرير: `docs/ENJAZ-COMPREHENSIVE-TEST-2026-12-03.md`.

1. `git archive HEAD | tar -x -C /tmp/wk_kt/src`، وانسخ `kt_*.py` و`start.sh`/`stop.sh` إلى `/tmp/wk_kt/`، و`secrets.json` للنسخة: `DEBUG=false`، مفتاح ملفات جديد، مفاتيح الذكاء `sk-kt-fake` و`DEEPSEEK_BASE_URL=http://127.0.0.1:8799`، وبقية مفاتيح الخدمات فارغة.
2. `migrate --settings=kt_live`، ثم `manage.py shell --settings=kt_live < seed.py` (ثم `seed_matrix*.py`، `seed_logo.py`).
3. `python mock_ai.py &` (الوضع في `/tmp/wk_kt/mock_mode`: good | 401 | 429 | 500 | garbage | refusal | slow)، ثم `start.sh` (الخادم والعامل تحت coverage).

| الملف | الطبقة |
|---|---|
| `kt.py` | مستخدم HTTP، وقراءة النماذج، ولقطات القاعدة في العملية نفسها وفرقها |
| `s01_data.py`، `s01b.py` | أثر كل عملية في المكتبة والمستندات والهوية ومساحة العمل |
| `s02_ai.py <mode>`، `s02b.py <mode>` | الأعمال المدفوعة بالذكاء الاصطناعي: نجاح وفشل، والخصم والاسترجاع من الدفتر |
| `s03_money.py` | 6 طلبات متزامنة على رصيد يكفي واحداً، وسعر قديم، وسجل شركة أخرى |
| `s04_fixes.py` | فحص حي لكل ملاحظة مُصلحة (KT-01 … KT-21). يحتاج `CLIENT_IP_HEADER: X-Forwarded-For` و`COUNTERS_DIR` في secrets النسخة، ويمسح العدادات في آخره |
| `s05_links.py` | ربط الاستوديو حياً: التوقيع ← قالب بريد، والفاتورة ← قراءة قالب مستند (مع الذكاء الوهمي تفشل القراءة لغياب الفراغات، وهذا متوقع) |
| `matrix.py GET\|POST <هويات>` | كل رابط × كل هوية، وبصمة كل جدول قبل الطلب وبعده |
| `sweep_*.json` | إعداد `Enjaz-Comprehensive-Test/tools/ui_sweep.py` (الجلسات تؤخذ بـ`kt.U(email)`) |
