from django.urls import path

from . import portal, public

app_name = 'shared'

urlpatterns = [
    path('c/<str:token>/', portal.open_portal, name='portal'),
    path('c/<str:token>/d/<int:pk>/', portal.document_file, name='portal_document'),
    path('c/<str:token>/d/<int:pk>/reply/', portal.reply, name='portal_reply'),
    path('c/<str:token>/d/<int:pk>/sign/', portal.sign, name='portal_sign'),
    path('c/<str:token>/p/<int:pk>/<str:kind>/', portal.presentation_file, name='portal_presentation'),
    path('<str:token>/', public.open_link, name='open'),
    path('<str:token>/file/', public.file, name='file'),
]
