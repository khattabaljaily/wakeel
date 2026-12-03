from PROJECT.settings import *   # noqa  (frozen copy: secrets DEBUG=false, real FILE_ENCRYPTION_KEY) — production-like
USE_REVERSE_PROXY_SSL_HEADER = True
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
