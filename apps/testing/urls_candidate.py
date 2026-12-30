"""Candidate runner, mounted at t/ on public and tenant hosts. Base: t/<slug>/<token>/ (runner:landing)."""
from django.urls import include, path

from . import views_candidate as v

app_name = "runner"

per_invitation = [
    path("", v.landing, name="landing"),
    path("start/", v.start, name="start"),
    path("check/", v.check, name="check"),
    path("decline/", v.decline, name="decline"),
    path("test/", v.test, name="test"),
    path("done/", v.done, name="done"),
    path("api/session/", v.api_session, name="api_session"),
    path("api/sync/", v.api_sync, name="api_sync"),
    path("api/goto/", v.api_goto, name="api_goto"),
    path("api/answer/", v.api_answer, name="api_answer"),
    path("api/mark/", v.api_mark, name="api_mark"),
    path("api/events/", v.api_events, name="api_events"),
    path("api/snapshot/", v.api_snapshot, name="api_snapshot"),
    path("api/pause/", v.api_pause, name="api_pause"),
    path("api/resume/", v.api_resume, name="api_resume"),
    path("api/submit/", v.api_submit, name="api_submit"),
    path("api/code/draft/", v.api_code_draft, name="api_code_draft"),
    path("api/code/run/", v.api_code_run, name="api_code_run"),
    path("api/code/run/<str:run_id>/", v.api_code_run_result, name="api_code_run_result"),
    path("api/code/submit/", v.api_code_submit, name="api_code_submit"),
    path("api/code/submission/", v.api_code_submission, name="api_code_submission"),
]

urlpatterns = [
    path("<slug:slug>/<str:token>/", include(per_invitation)),
]
