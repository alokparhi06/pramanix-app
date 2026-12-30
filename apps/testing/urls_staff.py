"""HR result screens, mounted at /results/ (pramanix/urls_tenant.py)."""
from django.urls import path

from . import views_staff as v

app_name = "results"

urlpatterns = [
    path("", v.result_list, name="list"),
    path("export.csv", v.result_export, name="export"),
    path("<uuid:attempt_id>/", v.result_detail, name="detail"),
    path("<uuid:attempt_id>/pdf/", v.report_pdf, name="pdf"),
    path("<uuid:attempt_id>/recommendation/", v.recommend, name="recommend"),
    path("<uuid:attempt_id>/status/", v.application_status, name="status"),
    path("<uuid:attempt_id>/regrade/<uuid:submission_id>/", v.regrade, name="regrade"),
    path("<uuid:attempt_id>/snapshots/<int:event_id>/", v.snapshot, name="snapshot"),
    path("<uuid:attempt_id>/reference-photo/", v.reference_photo, name="reference_photo"),
]
