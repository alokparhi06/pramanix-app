from django.urls import path

from . import views

app_name = "hiring"

urlpatterns = [
    # S20 / S21 job descriptions
    path("jds/", views.jd_list, name="jd_list"),
    path("jds/new/", views.jd_create, name="jd_create"),
    path("jds/skills/suggest/", views.skill_suggest, name="skill_suggest"),
    path("jds/<uuid:pk>/", views.jd_detail, name="jd_detail"),
    path("jds/<uuid:pk>/edit/", views.jd_edit, name="jd_edit"),
    path("jds/<uuid:pk>/duplicate/", views.jd_duplicate, name="jd_duplicate"),
    path("jds/<uuid:pk>/status/", views.jd_status, name="jd_status"),
    path("jds/<uuid:pk>/extract/", views.jd_reextract, name="jd_reextract"),
    path("jds/<uuid:pk>/source/", views.jd_source, name="jd_source"),
    path("jds/<uuid:pk>/skills/add/", views.jd_skill_add, name="jd_skill_add"),
    path("jds/<uuid:pk>/skills/<uuid:skill_id>/", views.jd_skill_update, name="jd_skill_update"),
    path("jds/<uuid:pk>/skills/<uuid:skill_id>/delete/", views.jd_skill_delete, name="jd_skill_delete"),
    path("jds/<uuid:pk>/candidates/new/", views.candidate_add, name="jd_candidate_add"),
    path("jds/<uuid:pk>/bulk/", views.bulk_upload, name="bulk_upload"),
    path("jds/<uuid:pk>/bulk/<uuid:job_id>/", views.bulk_status, name="bulk_status"),
    path("jds/<uuid:pk>/applications/bulk/", views.application_bulk, name="application_bulk"),
    # S30 / S31 / S32 candidates
    path("candidates/", views.candidate_list, name="candidate_list"),
    path("candidates/new/", views.candidate_add, name="candidate_add"),
    path("candidates/check-email/", views.check_email, name="check_email"),
    path("candidates/applications/<uuid:pk>/status/", views.application_status, name="application_status"),
    path("candidates/skills/<uuid:skill_id>/", views.cand_skill_update, name="cand_skill_update"),
    path("candidates/skills/<uuid:skill_id>/delete/", views.cand_skill_delete, name="cand_skill_delete"),
    path("candidates/<uuid:pk>/", views.candidate_detail, name="candidate_detail"),
    path("candidates/<uuid:pk>/edit/", views.candidate_edit, name="candidate_edit"),
    path("candidates/<uuid:pk>/notes/", views.candidate_notes, name="candidate_notes"),
    path("candidates/<uuid:pk>/resume/", views.resume_download, name="resume_download"),
    path("candidates/<uuid:pk>/resume/upload/", views.resume_upload, name="resume_upload"),
    path("candidates/<uuid:pk>/apply/", views.candidate_apply, name="candidate_apply"),
    path("candidates/<uuid:pk>/skills/add/", views.cand_skill_add, name="cand_skill_add"),
]
