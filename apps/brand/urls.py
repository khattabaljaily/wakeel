from django.urls import path

from . import views

app_name = 'brand'

urlpatterns = [
    path('<int:pk>/as-deck/', views.adopt_deck, name='adopt_deck'),
    path('<int:pk>/as-form/', views.adopt_form, name='adopt_form'),
    path('signature/stop/', views.stop_signature, name='stop_signature'),
    path('document-font/', views.document_font, name='document_font'),
    path('', views.studio, name='studio'),
    path('create/<str:element>/', views.create, name='create'),
    path('sample/<str:element>/', views.sample, name='sample'),
    path('kit/start/', views.kit_start, name='kit_start'),
    path('kit/rest/', views.kit_rest, name='kit_rest'),
    path('<int:pk>/', views.detail, name='detail'),
    path('<int:pk>/revise/', views.revise, name='revise'),
    path('<int:pk>/choose/<int:n>/', views.choose, name='choose'),
    path('<int:pk>/file/<path:name>', views.file, name='file'),
    path('<int:pk>/zip/', views.zip_all, name='zip'),
    path('<int:pk>/letterhead/', views.adopt_letterhead, name='adopt_letterhead'),
    path('<int:pk>/signature/', views.adopt_signature, name='adopt_signature'),
    path('<int:pk>/template/', views.adopt_template, name='adopt_template'),
    path('<int:pk>/delete/', views.delete, name='delete'),
]
