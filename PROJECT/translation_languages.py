"""The languages of the translation tool: the world's written languages. (The rest of Wakeel is Arabic and English only.)"""
from django.conf.locale import LANG_INFO

# Variants of a language already listed.
_SKIP = {'ar-dz', 'en-au', 'en-gb', 'es-ar', 'es-co', 'es-mx', 'es-ni', 'es-ve', 'sr-latn', 'zh-cn', 'zh-hk', 'zh-mo', 'zh-my',
         'zh-sg', 'zh-tw', 'io', 'ia', 'eo', 'dsb', 'hsb', 'udm'}
# Languages Django's table does not have.
_MORE = {
    'am': ('Amharic', 'አማርኛ'), 'as': ('Assamese', 'অসমীয়া'), 'ay': ('Aymara', 'Aymar aru'), 'bm': ('Bambara', 'Bamanankan'),
    'bo': ('Tibetan', 'བོད་སྐད་'), 'ceb': ('Cebuano', 'Cebuano'), 'co': ('Corsican', 'Corsu'), 'ee': ('Ewe', 'Eʋegbe'),
    'dv': ('Dhivehi', 'ދިވެހި'), 'dz': ('Dzongkha', 'རྫོང་ཁ'), 'fj': ('Fijian', 'Na Vosa Vakaviti'), 'fo': ('Faroese', 'Føroyskt'),
    'gn': ('Guarani', 'Avañeʼẽ'), 'gu': ('Gujarati', 'ગુજરાતી'), 'ha': ('Hausa', 'Hausa'), 'haw': ('Hawaiian', 'ʻŌlelo Hawaiʻi'),
    'ht': ('Haitian Creole', 'Kreyòl ayisyen'), 'jv': ('Javanese', 'Basa Jawa'), 'rw': ('Kinyarwanda', 'Ikinyarwanda'),
    'ku': ('Kurdish (Kurmanji)', 'Kurdî'), 'la': ('Latin', 'Latina'), 'lg': ('Luganda', 'Luganda'), 'ln': ('Lingala', 'Lingála'),
    'lo': ('Lao', 'ລາວ'), 'mg': ('Malagasy', 'Malagasy'), 'mi': ('Maori', 'Te Reo Māori'), 'mt': ('Maltese', 'Malti'),
    'ny': ('Chichewa', 'Chichewa'), 'om': ('Oromo', 'Afaan Oromoo'), 'or': ('Odia', 'ଓଡ଼ିଆ'), 'ps': ('Pashto', 'پښتو'),
    'qu': ('Quechua', 'Runa Simi'), 'rn': ('Kirundi', 'Ikirundi'), 'sa': ('Sanskrit', 'संस्कृतम्'), 'sd': ('Sindhi', 'سنڌي'),
    'si': ('Sinhala', 'සිංහල'), 'sm': ('Samoan', 'Gagana Samoa'), 'sn': ('Shona', 'chiShona'), 'so': ('Somali', 'Soomaali'),
    'st': ('Sesotho', 'Sesotho'), 'su': ('Sundanese', 'Basa Sunda'), 'ti': ('Tigrinya', 'ትግርኛ'), 'tk': ('Turkmen', 'Türkmen'),
    'tl': ('Filipino', 'Filipino'), 'tn': ('Tswana', 'Setswana'), 'to': ('Tongan', 'Lea faka-Tonga'), 'ts': ('Tsonga', 'Xitsonga'),
    'tw': ('Twi', 'Twi'), 'wo': ('Wolof', 'Wolof'), 'xh': ('Xhosa', 'isiXhosa'), 'yi': ('Yiddish', 'ייִדיש'), 'yo': ('Yoruba', 'Yorùbá'),
    'zu': ('Zulu', 'isiZulu'), 'ckb': ('Kurdish (Sorani)', 'کوردی'),
}

NAMES = {code: (info['name'], info['name_local']) for code, info in LANG_INFO.items() if 'name' in info and code not in _SKIP}
NAMES.update(_MORE)
NAMES.update({'zh-hans': ('Simplified Chinese', '简体中文'), 'zh-hant': ('Traditional Chinese', '繁體中文')})

ENGLISH = {code: english for code, (english, _local) in NAMES.items()}
RTL = ('ar', 'fa', 'he', 'ur', 'ps', 'sd', 'ug', 'ckb', 'yi', 'dv')
_FIRST = ('ar', 'en')

TRANSLATION_LANGUAGES = [
    (code, local if local == english else f'{local} — {english}')
    for code, (english, local) in sorted(NAMES.items(), key=lambda item: (item[0] not in _FIRST, item[0] != 'ar', item[1][0]))
]
