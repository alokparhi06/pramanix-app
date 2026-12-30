"""URLs served on a client subdomain (<slug>.pramanix.ai): staff UI, plus candidate/runner for dedicated installs."""
from django.urls import include, path

from apps.core import views as core_views
from apps.org import views_dashboard

urlpatterns = [
    path("", views_dashboard.dashboard, name="dashboard"),
    path("health", core_views.health, name="health"),
    path("i18n/set-language/", core_views.set_language, name="set_language"),
    path("media/s/<str:token>/", core_views.media_signed, name="media_signed"),
    path("accounts/", include("apps.accounts.urls")),
    path("settings/", include("apps.org.urls")),
    path("", include("apps.hiring.urls")),  # /jds/, /candidates/
    path("", include("apps.assessments.urls")),  # /assessments/, /bank/
    path("results/", include("apps.testing.urls_staff")),
    path("audit/", include("apps.audit.urls")),
    path("ai/", include("apps.ai.urls")),
    path("support/", include("apps.tenancy.urls_support")),
    # candidate side on a dedicated install (acme.pramanix.ai/candidate)
    path("candidate/", include("apps.candidates_global.urls")),
    path("t/", include("apps.testing.urls_candidate")),
    path("v/", include("apps.sharing.urls")),
]

handler404 = "apps.core.errors.not_found"
handler403 = "apps.core.errors.forbidden"
handler500 = "apps.core.errors.server_error"
