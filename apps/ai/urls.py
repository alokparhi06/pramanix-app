from django.urls import path

from . import views

app_name = "ai"

urlpatterns = [
    path("jobs/<uuid:pk>/", views.job_status, name="job_status"),
    path("jobs/<uuid:pk>/retry/", views.job_retry, name="job_retry"),
]
