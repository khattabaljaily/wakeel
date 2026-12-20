from django.conf import settings


def interface_languages(request):
    """The languages the screens come in (the language menu lists these, not every language a document can be written in)."""
    return {'INTERFACE_LANGUAGES': settings.INTERFACE_LANGUAGES}


def meta_features(request):
    """Which Meta-backed screens are switched on: each needs permissions Meta has approved (listed in secrets.json)."""
    return {'META_FEATURES': {'insights': bool(settings.META_INSIGHTS_SCOPES), 'inbox': bool(settings.META_INBOX_SCOPES),
                              'ads': bool(settings.META_ADS_SCOPES)}}
