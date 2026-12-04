from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from apps.documents import verify as documents_verify
from apps.forms.public import fill as form_fill
from django.utils.translation import gettext_lazy as _
from django.views.i18n import JavaScriptCatalog

admin.site.site_header = _('إدارة وكيل')
admin.site.site_title = _('وكيل')


def _admin_login(request, extra_context=None):
    """The admin has no sign-in page of its own: it sends people to the app's, which has the brakes against guessing (an
    admin page that checked passwords itself would let anyone guess a superuser's, found by the second reviewer, 2026-12-04)."""
    from django.contrib.auth.views import redirect_to_login
    from django.urls import reverse
    if request.user.is_authenticated:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    return redirect_to_login(request.GET.get('next') or reverse('admin:index'), reverse('accounts:login'))


admin.site.login = _admin_login

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path('jsi18n/', JavaScriptCatalog.as_view(), name='javascript-catalog'),
    path('ops/', include('apps.ops.urls')),
    path('accounts/', include('apps.accounts.urls')),
    path('company/social/', include('apps.social.urls')),
    path('meta/', include('apps.social.public_urls')),
    path('company/activity/', include('apps.audit.urls')),
    path('company/wallet/', include('apps.credits.urls')),
    path('app/documents/', include('apps.library.urls')),
    path('app/assets/', include('apps.assets.urls')),
    path('cal/', include('apps.assets.public_urls')),
    path('app/documents/d/', include('apps.documents.urls')),
    path('app/documents/share/', include('apps.sharing.urls')),
    path('s/', include('apps.sharing.public_urls')),
    path('app/ai/identity/', include('apps.brand.urls')),
    path('app/ai/presentations/', include('apps.presentations.urls')),
    path('app/forms/', include('apps.forms.urls')),
    path('app/tasks/', include('apps.tasks.urls')),
    path('app/notes/', include('apps.notes.urls')),
    path('app/contacts/', include('apps.contacts.urls')),
    path('app/announcements/', include('apps.announcements.urls')),
    path('app/mail/', include('apps.mail.urls')),
    path('app/ai/marid/', include('apps.assistant.urls')),
    path('app/ai/', include('apps.docops.urls')),
    path('app/ai/', include('apps.docops.service_urls')),
    path('v/<str:code>/', documents_verify.verify, name='verify'),
    path('f/<str:code>/', form_fill, name='fill'),
    path('company/letterheads/', include('apps.identity.urls')),
    path('billing/', include('apps.billing.urls')),
    path('company/', include('apps.companies.urls')),
    path('app/', include('apps.content.urls')),
    path('app/insights/', include('apps.insights.urls')),
    path('app/competitors/', include('apps.insights.competitor_urls')),
    path('app/inbox/', include('apps.inbox.urls')),
    path('app/ads/', include('apps.ads.urls')),
    path('report/', include(('apps.insights.public_urls', 'insights_public'))),
    path('whatsapp/', include('apps.whatsapp.urls')),
    path('studio/', include('apps.studio.urls')),
    path('api/', include('apps.api.urls')),
    path('review/', include('apps.content.review_urls')),
    path('notifications/', include('apps.notifications.urls')),
    path('', include('apps.core.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
