from django.urls import path

from . import views

app_name = "org"

urlpatterns = [
    path("", views.settings_view, name="settings"),
    path("logo/", views.logo, name="logo"),
    path("ai/test/", views.ai_test, name="ai_test"),
    path("email/test/", views.email_test, name="email_test"),
    path("retention/preview/", views.retention_preview, name="retention_preview"),
    path("language/translate/", views.translate_language, name="translate_language"),
    path("<slug:section>/", views.settings_view, name="section"),
]
