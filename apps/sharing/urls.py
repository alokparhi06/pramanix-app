"""Mounted at v/ on public and tenant hosts."""
from django.urls import path

from . import views

app_name = "sharing"

urlpatterns = [
    path("my/<slug:slug>/<uuid:invitation_id>/", views.report, name="report"),
    path("my/<slug:slug>/<uuid:invitation_id>/share/", views.share_create, name="share_create"),
    path("my/<slug:slug>/<uuid:invitation_id>/revoke/", views.share_revoke, name="share_revoke"),
    path("<str:public_id>/", views.verify, name="verify"),
    path("<str:public_id>/og.png", views.og_image, name="og_image"),
]
