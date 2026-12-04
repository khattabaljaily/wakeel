import json
import sys
from pathlib import Path

from django.contrib.messages import constants as messages
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
SECRETS_FILE = BASE_DIR / 'secrets.json'


def load_secrets():
    try:
        with SECRETS_FILE.open(encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError as exc:
        raise ImproperlyConfigured('Create secrets.json in project root (see secrets.example.json)') from exc


creds = load_secrets()


def get_secret(key, default=None):
    if key in creds:
        return creds[key]
    if default is not None:
        return default
    raise ImproperlyConfigured(f'Missing "{key}" in secrets.json')


SECRET_KEY = get_secret('SECRET_KEY')
DEBUG = get_secret('DEBUG', False)
ALLOWED_HOSTS = get_secret('ALLOWED_HOSTS', [])


def _build_default_csrf_trusted_origins(hosts):
    trusted_origins = []
    for host in hosts:
        host = str(host).strip()
        if not host or host == '*':
            continue
        if '://' in host:
            trusted_origins.append(host)
            continue
        trusted_origins.append(f'https://{host}')
        trusted_origins.append(f'http://{host}')
    return list(dict.fromkeys(trusted_origins))


CSRF_TRUSTED_ORIGINS = get_secret(
    'CSRF_TRUSTED_ORIGINS',
    _build_default_csrf_trusted_origins(ALLOWED_HOSTS),
)

if get_secret('USE_REVERSE_PROXY_SSL_HEADER', False):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Production is HTTPS-only, so never send the session or CSRF cookie over plain HTTP.
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
# HTTPS hardening from secrets.json, off unless set (the proxy may already do it; Khattab Test KT-17): "SECURE_HSTS_SECONDS":
# 31536000 tells browsers to use HTTPS only for a year; "SECURE_SSL_REDIRECT": true sends plain HTTP to HTTPS.
SECURE_HSTS_SECONDS = int(get_secret('SECURE_HSTS_SECONDS', 0))
SECURE_HSTS_INCLUDE_SUBDOMAINS = bool(get_secret('SECURE_HSTS_INCLUDE_SUBDOMAINS', False))
SECURE_SSL_REDIRECT = bool(get_secret('SECURE_SSL_REDIRECT', False))
# Content-Security-Policy of every page that does not set its own (apps.core.middleware). Only this site and the CDN of Bootstrap and
# DataTables may run scripts or styles; no plugins, no other site may frame the app. Inline scripts are still allowed (many pages
# have them). Cloudflare adds its Web Analytics beacon to every page (production sits behind Cloudflare): its two addresses are
# allowed. An empty string in secrets.json turns it off.
CONTENT_SECURITY_POLICY = get_secret('CONTENT_SECURITY_POLICY', (
    "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://static.cloudflareinsights.com; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; font-src 'self' data: https://cdn.jsdelivr.net; "
    "img-src 'self' data: blob: https:; media-src 'self' blob: https:; connect-src 'self' https://cloudflareinsights.com; worker-src 'self'; manifest-src 'self'; "
    "frame-src 'self' blob: data:; frame-ancestors 'self'; object-src 'self'; base-uri 'self'"))   # 'self': the PDF preview of a presentation is an <object>
# The address of Django's admin (the database editor of the superusers). Production sets its own in secrets.json, so the bots
# that try /admin/ on every site find nothing.
ADMIN_URL = (str(get_secret('ADMIN_URL', '') or 'admin').strip('/') or 'admin') + '/'      # never empty: '' would be '/'


# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'widget_tweaks',
    'rest_framework',
    'apps.core',
    'apps.accounts',
    'apps.companies',
    'apps.content',
    'apps.studio',
    'apps.jobs',
    'apps.api',
    'apps.notifications',
    'apps.social',
    'apps.insights',
    'apps.whatsapp',
    'apps.inbox',
    'apps.ads',
    'apps.ops',
    'apps.audit',
    'apps.credits',
    'apps.billing',
    'apps.money',
    'apps.identity',
    'apps.library',
    'apps.assets',
    'apps.documents',
    'apps.docops',
    'apps.sharing',
    'apps.brand',
    'apps.presentations',
    'apps.forms',
    'apps.tasks',
    'apps.notes',
    'apps.contacts',
    'apps.announcements',
    'apps.mail',
    'apps.assistant',
    'enjaz_operators',
]

RUNNING_TESTS = 'test' in sys.argv[1:2]
if RUNNING_TESTS:
    # A company-scoped model used only by the isolation tests (apps/core/tests_tenancy.py).
    INSTALLED_APPS += ['apps.core.testapp']

# The studio pieces drawn from fixed templates (everything but the logo) are not sold: their level is not worth the price
# (owner, 2026-12-04). Tests keep the sale paths covered.
BRAND_TEMPLATE_SALES = get_secret('BRAND_TEMPLATE_SALES', False) or RUNNING_TESTS
# The pieces the new AI designer makes (apps.brand.designer). On by default in local development; production switches it on
# with BRAND_AI_PIECES in secrets.json, at the owner's order.
BRAND_AI_PIECES = get_secret('BRAND_AI_PIECES', DEBUG) and not RUNNING_TESTS
BRAND_AI_CAP_USD = float(get_secret('BRAND_AI_CAP_USD', 3.0))

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'apps.core.middleware.LanguageMiddleware',
    'apps.accounts.middleware.PendingAccountMiddleware',
    'apps.companies.middleware.CurrentCompanyMiddleware',
    'apps.credits.middleware.PaymentRefusedMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'PROJECT.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'django.template.context_processors.media',
                'django.template.context_processors.i18n',
                'apps.core.context_processors.interface_languages',
                'apps.companies.context_processors.current_company',
                'apps.notifications.context_processors.notifications',
                'apps.ops.context_processors.ops',
                'apps.credits.context_processors.wallet',
                'apps.library.context_processors.library_alerts',
                'apps.assets.context_processors.asset_alerts',
                'enjaz_operators.context_processors.operator',
            ],
        },
    },
]

WSGI_APPLICATION = 'PROJECT.wsgi.application'


# Database
DATABASES = {
    'default': get_secret('DATABASE')
}
# Local development may use SQLite; resolve its file relative to the project.
if DATABASES['default']['ENGINE'].endswith('sqlite3'):
    DATABASES['default']['NAME'] = str(BASE_DIR / DATABASES['default']['NAME'])

AUTH_USER_MODEL = 'accounts.User'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]


# Internationalization
LANGUAGE_CODE = 'ar'
# The screens are in Arabic and English only (owner's decision, 2026-11-25); the other catalogs in locale/ stay on disk, unused.
INTERFACE_LANGUAGES = [
    ('ar', 'العربية'),
    ('en', 'English'),
]
# LANGUAGES is wider: the languages a company can WRITE in (documents, letterheads, presentations, translations), the same 16
# as MyDocHub and TakeWing (the names are the languages' own). Wakeel's own texts are written in Arabic and translated to
# English; the texts that came from MyDocHub are written in English.
LANGUAGES = [
    ('ar', 'العربية'),
    ('en', 'English'),
    ('tr', 'Türkçe'),
    ('de', 'Deutsch'),
    ('fr', 'Français'),
    ('es', 'Español'),
    ('pt', 'Português'),
    ('it', 'Italiano'),
    ('ru', 'Русский'),
    ('zh-hans', '简体中文'),
    ('ja', '日本語'),
    ('ko', '한국어'),
    ('hi', 'हिन्दी'),
    ('id', 'Bahasa Indonesia'),
    ('fa', 'فارسی'),
    ('am', 'አማርኛ'),
]
# Django ships no Amharic; register it so get_language_info and the language menu know its name.
from django.conf.locale import LANG_INFO  # noqa: E402
LANG_INFO.setdefault('am', {'bidi': False, 'code': 'am', 'name': 'Amharic', 'name_local': 'አማርኛ'})
# Arabic unless the user picked another language (saved on their account, or in this cookie before
# they sign in). The browser's language is deliberately ignored: many phones in our markets are set
# to English while their owners expect Arabic. See apps.core.middleware.LanguageMiddleware.
LANGUAGE_COOKIE_NAME = 'wakeel_lang'
LANGUAGE_COOKIE_AGE = 60 * 60 * 24 * 365
LOCALE_PATHS = [
    BASE_DIR / 'locale',
    BASE_DIR / 'locale_extra',      # Amharic for Django's humanize texts (makemessages leaves this folder alone)
]
# Server-side default only: every company works in its own timezone
# (see CurrentCompanyMiddleware).
TIME_ZONE = 'Asia/Qatar'
USE_I18N = True
USE_TZ = True


# Static & media files
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}
# Tests run without collectstatic, so they can't use the hashed manifest.
if 'test' in sys.argv:
    STORAGES['staticfiles']['BACKEND'] = 'django.contrib.staticfiles.storage.StaticFilesStorage'
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
# Private files (company documents, letterheads, the library): NOT under MEDIA, never served by the web server, only by a
# view that checks access, and encrypted on disk with a key per company derived from FILE_ENCRYPTION_KEY
# (apps/core/filecrypto.py, apps/core/storage.py).
PRIVATE_ROOT = BASE_DIR / 'private'
if RUNNING_TESTS:
    # Tests write private files to a throwaway folder, never into the real private one.
    import tempfile
    PRIVATE_ROOT = Path(tempfile.mkdtemp(prefix='wakeel-test-private-'))
# Keep a copy of the master key OUTSIDE the server: without it the files cannot be read again. Production refuses to
# start without one (create it with: manage.py make_file_key).
from apps.core.filecrypto import load_key  # noqa: E402
FILE_ENCRYPTION_KEY = load_key(get_secret('FILE_ENCRYPTION_KEY', ''), dev=DEBUG or RUNNING_TESTS, secret_key=SECRET_KEY)
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Caches. 'default' stays in each process's memory: it holds rendered PDFs of documents, which must never be written to disk in
# the clear. 'counters' holds only the brakes against guessing (logins, shared-link passwords, public pages): they must be the
# same for every gunicorn worker, so they live in files (apps.core.throttle).
CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
    'counters': {'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
                 'LOCATION': get_secret('COUNTERS_DIR', str(BASE_DIR / 'counters')), 'OPTIONS': {'MAX_ENTRIES': 20000}},
}
if RUNNING_TESTS:
    CACHES['counters'] = {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'counters'}

# The visitor's real address. Behind a proxy every request comes from the proxy, so the address is read from the header the
# proxy sets: "CF-Connecting-IP" behind Cloudflare, "X-Real-IP" behind nginx alone. Empty = no proxy (REMOTE_ADDR). Set it only
# when the server cannot be reached around the proxy, or a visitor could write the header himself.
CLIENT_IP_HEADER = get_secret('CLIENT_IP_HEADER', '')

# The design preview is shown in a same-origin iframe inside the post editor.
X_FRAME_OPTIONS = 'SAMEORIGIN'


# Authentication
AUTHENTICATION_BACKENDS = ['apps.accounts.backends.EmailOrUsernameBackend']
LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'core:dashboard'
LOGOUT_REDIRECT_URL = 'core:home'
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30  # 30 days
SESSION_COOKIE_NAME = 'wakeel_sessionid'
CSRF_COOKIE_NAME = 'wakeel_csrftoken'

MESSAGE_TAGS = {
    messages.DEBUG: 'alert-secondary',
    messages.INFO: 'alert-info',
    messages.SUCCESS: 'alert-success',
    messages.WARNING: 'alert-warning',
    messages.ERROR: 'alert-danger',
}


# REST framework: the API is consumed by the app's own AJAX calls, so it
# rides on the session cookie (with CSRF) rather than tokens.
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework.authentication.SessionAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_RENDERER_CLASSES': (
        'rest_framework.renderers.JSONRenderer',
    ),
}

# Public address of the site, used for links in emails (password reset,
# notifications) and for images that Meta must download when publishing.
SITE_URL = get_secret('SITE_URL', 'http://127.0.0.1:8000').rstrip('/')

# Email: SMTP when EMAIL_HOST is set, otherwise messages are printed to the console.
EMAIL_HOST = get_secret('EMAIL_HOST', '')
EMAIL_PORT = get_secret('EMAIL_PORT', 587)
EMAIL_HOST_USER = get_secret('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = get_secret('EMAIL_HOST_PASSWORD', '')
# Port 465 speaks SSL from the start (EMAIL_USE_SSL); port 587 upgrades with STARTTLS (EMAIL_USE_TLS).
EMAIL_USE_SSL = get_secret('EMAIL_USE_SSL', False)
EMAIL_USE_TLS = get_secret('EMAIL_USE_TLS', not EMAIL_USE_SSL) and not EMAIL_USE_SSL
EMAIL_TIMEOUT = 15
EMAIL_BACKEND = ('django.core.mail.backends.smtp.EmailBackend' if EMAIL_HOST
                 else 'django.core.mail.backends.console.EmailBackend')
DEFAULT_FROM_EMAIL = get_secret('DEFAULT_FROM_EMAIL', 'وكيل <no-reply@wakeel.local>')
# Shown on the terms and privacy pages: who provides Wakeel, in English and Arabic (left out when empty), and
# where subscribers reach a person, including data deletion requests.
LEGAL_ENTITY = get_secret('LEGAL_ENTITY', '')
LEGAL_ENTITY_AR = get_secret('LEGAL_ENTITY_AR', '') or LEGAL_ENTITY
SUPPORT_EMAIL = get_secret('SUPPORT_EMAIL', '')
PASSWORD_RESET_TIMEOUT = 60 * 60 * 24  # 1 day

# Wakeel is a SaaS: anyone can sign up and create their own company workspace.
# The operating model (enjaz-operators): Enjaz develops Wakeel, an operator offers it to each company, chosen by the
# company's country. Each operator's payment keys: secrets.json "GATEWAYS": {"jovia": {...}}.
ENJAZ_OPERATORS = {'PRODUCT': 'wakeel', 'ACCOUNT': 'apps.companies.operators.of_request'}

# Card payments for top-ups go through the company's operator (enjaz-operators). Each operator's keys live only in secrets.json:
#   "GATEWAYS": {"jovia": {"secret_key": ..., "webhook_secret": ...}}
# or, with no secret key, one Stripe payment link per package, filed by currency and amount: "PAYMENT_LINKS": {"jovia": {"QAR:50": "https://buy.stripe.com/...", ...}} (packages are in riyals; a dollar-era key such as "50" is never used)
# (link: fixed price in QAR, quantity not adjustable, after payment back to SITE_URL/company/wallet/?paid=1) plus the webhook secret.
# Point the operator's Stripe webhook at SITE_URL/billing/webhook/<operator>/ (events checkout.session.completed,
# checkout.session.async_payment_succeeded, checkout.session.expired). Without keys the Pay buttons stay disabled.
GATEWAY_KEYS = get_secret('GATEWAYS', {}) or {}
PAYMENT_LINKS = get_secret('PAYMENT_LINKS', {}) or {}

ALLOW_REGISTRATION = get_secret('ALLOW_REGISTRATION', True)


# AI: strategy, captions and rewrites all go through apps.ai, which routes each call by its tier (apps/ai/client.py):
#   interactive  a person is waiting (the month plan, a rewrite, brand autofill)  -> Claude Sonnet: fast, same cost as DeepSeek
#   background   nobody waits (reports, lessons, comment triage)                    -> DeepSeek: the cheapest
#   premium      the best quality, for a service that asks for it                   -> Claude Opus
# Measured 2026-11-18 on the same month plans: quality was close, Sonnet took 36-43 s against DeepSeek's 160-177 s and cost the
# same (about $0.07 a plan), Opus about $0.21. A tier whose provider has no key falls back to the other one.
AI_PROVIDER = get_secret('AI_PROVIDER', 'anthropic')   # which provider's key is named when no key is set at all
ANTHROPIC_API_KEY = get_secret('ANTHROPIC_API_KEY', '')
ANTHROPIC_MODEL = get_secret('ANTHROPIC_MODEL', 'claude-opus-5-5')                 # premium
ANTHROPIC_MODEL_FAST = get_secret('ANTHROPIC_MODEL_FAST', 'claude-sonnet-5-5')     # interactive
DEEPSEEK_API_KEY = get_secret('DEEPSEEK_API_KEY', '')
DEEPSEEK_MODEL = get_secret('DEEPSEEK_MODEL', 'deepseek-v4-pro')                   # background
DEEPSEEK_BASE_URL = get_secret('DEEPSEEK_BASE_URL', 'https://api.deepseek.com')
AI_TIERS = get_secret('AI_TIERS', {
    'interactive': ['anthropic', ANTHROPIC_MODEL_FAST],
    'background': ['deepseek', DEEPSEEK_MODEL],
    'assistant': ['deepseek', DEEPSEEK_MODEL],         # Marid's free chat (short turns, tools): the cheapest
    'premium': ['anthropic', ANTHROPIC_MODEL],
})
# Spend guards (apps/credits/guards.py): the platform's monthly AI budget in USD (0 = no limit), and per company the paid jobs an
# hour and the refunds a day.
AI_MONTHLY_BUDGET_USD = get_secret('AI_MONTHLY_BUDGET_USD', 100)
AI_MAX_CHARGES_PER_HOUR = get_secret('AI_MAX_CHARGES_PER_HOUR', 120)
AI_MAX_REFUNDS_PER_DAY = get_secret('AI_MAX_REFUNDS_PER_DAY', 30)
# A form is paid once when it is made; its answers are free up to this many (keeps the cost of one form bounded).
FORM_MAX_RESPONSES = int(get_secret('FORM_MAX_RESPONSES', 1000))
# Marid (apps.assistant): the chat is free for the person, so what it costs the platform is bounded per person per day.
ASSISTANT_DAILY_MESSAGES = int(get_secret('ASSISTANT_DAILY_MESSAGES', 60))
ASSISTANT_HISTORY = 12               # the last messages the assistant reads each time
# The company mailbox (apps.mail) connects only to public mail servers; the tests run a local fake server.
MAIL_ALLOW_PRIVATE_HOSTS = RUNNING_TESTS
# DeepSeek charges less off-peak. The window, in UTC as [start, end], may cross midnight.
DEEPSEEK_OFF_PEAK_UTC = get_secret('DEEPSEEK_OFF_PEAK_UTC', ['16:30', '00:30'])
# Prices (USD per million tokens) for models other than DeepSeek and Claude, whose prices are built in (apps.ai.pricing).
# 0 means unknown: those calls show no cost.
AI_PRICE_INPUT_PER_MTOK = get_secret('AI_PRICE_INPUT_PER_MTOK', 0)
AI_PRICE_OUTPUT_PER_MTOK = get_secret('AI_PRICE_OUTPUT_PER_MTOK', 0)
AI_KEY_NAME = 'DEEPSEEK_API_KEY' if AI_PROVIDER == 'deepseek' else 'ANTHROPIC_API_KEY'
AI_ENABLED = bool(DEEPSEEK_API_KEY or ANTHROPIC_API_KEY)


# Direct publishing to Facebook and Instagram through a Meta app (developers.facebook.com).
# Its "Valid OAuth Redirect URI" must be SITE_URL + /company/social/meta/callback/.
META_APP_ID = get_secret('META_APP_ID', '')
META_APP_SECRET = get_secret('META_APP_SECRET', '')
META_GRAPH_VERSION = get_secret('META_GRAPH_VERSION', 'v23.0')
META_ENABLED = bool(META_APP_ID and META_APP_SECRET)
# While the Meta app is under review, connecting Facebook/Instagram is a "coming soon" for everyone except the system admins and
# the e-mails listed here (the owner's testers and Meta's reviewer account). When Meta approves the app, set "META_PUBLIC": true
# in secrets.json (and restart): every company can connect.
META_PUBLIC = bool(get_secret('META_PUBLIC', False))
META_PREVIEW_EMAILS = [str(e).strip().lower() for e in (get_secret('META_PREVIEW_EMAILS', []) or [])]
# Extra Meta permissions asked at connect time, off by default: Meta refuses the whole login dialog when it asks
# for a permission the app hasn't added. Add them to the Meta app (and pass app review), then list them here:
# analytics: ["read_insights", "instagram_manage_insights"];
# inbox: ["pages_read_user_content", "pages_manage_engagement", "instagram_manage_comments"].
# Without them publishing works, and engagement (likes, comments, shares) is still read.
META_INSIGHTS_SCOPES = get_secret('META_INSIGHTS_SCOPES', [])
META_INBOX_SCOPES = get_secret('META_INBOX_SCOPES', [])
# Paid promotion drafts (apps.ads). Off by default: set ["ads_management"] once the Meta app is approved for it.
META_ADS_SCOPES = get_secret('META_ADS_SCOPES', [])

# WhatsApp Business Cloud API, for client approvals (apps.whatsapp). Off until a token and number are set.
WHATSAPP_TOKEN = get_secret('WHATSAPP_TOKEN', '')
WHATSAPP_PHONE_NUMBER_ID = get_secret('WHATSAPP_PHONE_NUMBER_ID', '')
WHATSAPP_VERIFY_TOKEN = get_secret('WHATSAPP_VERIFY_TOKEN', '')
WHATSAPP_APP_SECRET = get_secret('WHATSAPP_APP_SECRET', '') or META_APP_SECRET
WHATSAPP_REVIEW_TEMPLATE = get_secret('WHATSAPP_REVIEW_TEMPLATE', 'wakeel_plan_review')
WHATSAPP_TEMPLATE_LANGUAGE = get_secret('WHATSAPP_TEMPLATE_LANGUAGE', 'ar')
WHATSAPP_ENABLED = bool(WHATSAPP_TOKEN and WHATSAPP_PHONE_NUMBER_ID)

# TikTok app (developers.tiktok.com) with Login Kit and the Content Posting API (scope video.upload): designs are
# sent to the creator's TikTok inbox to finish posting. Its redirect URI must be SITE_URL + /company/social/tiktok/callback/
# (https only), and SITE_URL + /media/publish/ must be a verified URL prefix so TikTok can fetch the images.
TIKTOK_CLIENT_KEY = get_secret('TIKTOK_CLIENT_KEY', '')
TIKTOK_CLIENT_SECRET = get_secret('TIKTOK_CLIENT_SECRET', '')
TIKTOK_ENABLED = bool(TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET)


# Design studio: post images are rendered from HTML templates by headless Chrome.
# Leave CHROME_PATH empty to use Playwright's own bundled Chromium.
CHROME_PATH = get_secret('CHROME_PATH', '')

# Web Push (installed app / browser notifications). Generate keys with `manage.py vapid_keys`.
# Notifications are kept this long (manage.py prune_notifications, once a day): read ones, then the ones nobody read.
NOTIFICATION_KEEP_READ_DAYS, NOTIFICATION_KEEP_UNREAD_DAYS = 30, 90
VAPID_PUBLIC_KEY = get_secret('VAPID_PUBLIC_KEY', '')
VAPID_PRIVATE_KEY = get_secret('VAPID_PRIVATE_KEY', '')
VAPID_SUBJECT = get_secret('VAPID_SUBJECT', 'mailto:no-reply@example.com')
PUSH_IN_BACKGROUND = 'test' not in sys.argv

# Backups (manage.py backup, run daily by a systemd timer in production). See apps.ops.backup.
BACKUP_DIR = get_secret('BACKUP_DIR', str(BASE_DIR.parent.parent / 'backups' / 'wakeel'))
BACKUP_KEEP_DAILY = get_secret('BACKUP_KEEP_DAILY', 7)
BACKUP_KEEP_WEEKLY = get_secret('BACKUP_KEEP_WEEKLY', 4)
BACKUP_MAX_GB = get_secret('BACKUP_MAX_GB', 20)          # never let backups grow past this
BACKUP_MIN_FREE_GB = get_secret('BACKUP_MIN_FREE_GB', 10)  # and always leave this much disk free

# Background worker (manage.py run_worker) poll interval, in seconds.
WORKER_POLL_SECONDS = 2
