"""Read-only support access on a tenant host (/support/)."""
from django.urls import path

from . import views_support as v

app_name = "support"

urlpatterns = [
    path("", v.overview, name="overview"),
    path("enter/<str:token>/", v.enter, name="enter"),
    path("exit/", v.exit_support, name="exit"),
]
