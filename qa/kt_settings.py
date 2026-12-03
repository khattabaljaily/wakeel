from PROJECT.settings import *   # noqa
EMAIL_BACKEND = 'django.core.mail.backends.filebased.EmailBackend'; EMAIL_FILE_PATH = '/tmp/wk_kt/mail'
MEDIA_ROOT = '/tmp/wk_kt/media'
PRIVATE_ROOT = Path('/tmp/wk_kt/private')
ALLOWED_HOSTS = ['127.0.0.1', 'localhost']
