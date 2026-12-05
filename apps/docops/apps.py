from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class DocopsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.docops'
    verbose_name = _('Document services')

    def ready(self):
        from enjaz_docai import languages

        from PROJECT.translation_languages import ENGLISH, RTL

        from . import signals  # noqa: F401  (connects the file clean-up)
        # The shared library names only some languages: tell it the names and the reading direction of all of ours.
        languages.NAMES.update(ENGLISH)
        languages.RTL = languages.RTL | frozenset(RTL)
