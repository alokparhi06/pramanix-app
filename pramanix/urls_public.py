"""URLs served on install-wide hosts (app.pramanix.ai candidates, verify.pramanix.ai, internal API)."""
from django.urls import include, path
from django.views.generic import RedirectView

from apps.core import views as core_views

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="candidate:login", permanent=False), name="public_home"),
    path("health", core_views.health, name="health"),
    path("i18n/set-language/", core_views.set_language, name="set_language"),
    path("media/s/<str:token>/", core_views.media_signed, name="media_signed"),
    path("candidate/", include("apps.candidates_global.urls")),
    path("t/", include("apps.testing.urls_candidate")),
    path("v/", include("apps.sharing.urls")),
    path("internal/v1/", include("apps.control_link.urls_internal")),
]

handler404 = "apps.core.errors.not_found"
handler403 = "apps.core.errors.forbidden"
handler500 = "apps.core.errors.server_error"
