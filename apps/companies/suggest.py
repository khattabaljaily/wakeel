"""Write a company's details in the other language (Arabic <-> English), as a suggestion the person reviews."""
import json

from apps.ai import client

SYSTEM = (
    'You write the official details of a company in {language}, as a company registered in an Arab country prints them on its '
    'papers. Translate descriptive words (company, trading, information technology), transliterate proper names, use the usual '
    'legal form (ذ.م.م <-> W.L.L.), keep numbers. Reply with JSON holding the same keys. ' + client.UNTRUSTED_NOTE)


def suggest_details(values, target):
    schema = {'type': 'object', 'additionalProperties': False, 'required': list(values),
              'properties': {key: {'type': 'string'} for key in values}}
    return client.call_json(SYSTEM.format(language={'ar': 'Arabic', 'en': 'English'}[target]),
                            client.wrap_untrusted('company details', json.dumps(values, ensure_ascii=False)), schema,
                            tier='background', effort='low', max_tokens=2000)
