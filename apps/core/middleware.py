from django.conf import settings
from django.utils import translation

SUPPORTED = {code for code, _ in settings.INTERFACE_LANGUAGES}


def preferred_language(request):
    """The user's saved language, else the cookie, else Arabic (never the browser's Accept-Language)."""
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated and user.language in SUPPORTED:
        return user.language
    cookie = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
    return cookie if cookie in SUPPORTED else settings.LANGUAGE_CODE


class LanguageMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        language = preferred_language(request)
        translation.activate(language)
        request.LANGUAGE_CODE = language
        response = self.get_response(request)
        response.headers.setdefault('Content-Language', language)
        # The app never uses the camera, microphone, location, payments or USB: no page (or anything injected into one) may ask.
        response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), payment=(), usb=()')
        if settings.CONTENT_SECURITY_POLICY:          # a page with its own (a shared file, a mail frame) keeps it
            response.headers.setdefault('Content-Security-Policy', settings.CONTENT_SECURITY_POLICY)
        return response
