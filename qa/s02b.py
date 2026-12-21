import sys
import s02_ai as S
from s02_ai import run, o, out
import json
tests = [
 ('presentation: confirm', lambda: o.post('/app/ai/presentations/new/', {'title': 'عرض الشركة', 'brief': 'عرض تعريفي عن الشركة وخدماتها', 'language': 'ar', 'slides': '5', 'tier': 'standard', 'audience': 'عملاء', 'tone': 'رسمي', 'confirm': '1', 'expected_points': '1000'})),
 ('document: AI write (no template)', lambda: o.post('/app/documents/d/new/letter/', {'action': 'write_letterhead', 'expected_points_letterhead': '1000', 'doc_type': 'خطاب تعريف بالراتب', 'category': 'company', 'language': 'ar', 'recipient': 'البنك', 'instructions': 'خطاب تعريف براتب الموظف أحمد', 'expected_points_write': '1000'})),
 ('document: AI write + new template', lambda: o.post('/app/documents/d/new/letter/', {'action': 'write_new_template', 'doc_type': 'شهادة خبرة', 'category': 'employees', 'language': 'ar', 'recipient': 'من يهمه الأمر', 'instructions': 'شهادة خبرة للموظف أحمد', 'expected_points_template': '2000'})),
]
for m in sys.argv[1:]:
    for n, f in tests:
        try: run(n, f, m)
        except Exception as e: print('ERROR', n, repr(e)[:300])
json.dump(out, open('/tmp/wk_kt/out/s02b.json', 'w'), ensure_ascii=False, indent=1, default=str)
