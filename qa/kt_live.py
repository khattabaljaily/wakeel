from kt_settings import *   # noqa
DATABASES['default']['NAME'] = 'kt_wakeel_live'
# Plain-HTTP test server: secure cookies would never be sent back (production keeps them secure).
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
