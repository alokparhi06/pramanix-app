from django.urls import path

from . import views

app_name = "candidate"

urlpatterns = [
    path("", views.home, name="home"),
    path("login/", views.login_view, name="login"),
    path("login/code/", views.verify_view, name="verify"),
    path("login/resend/", views.resend_view, name="resend"),
    path("logout/", views.logout_view, name="logout"),
    path("open/<uuid:client_id>/<uuid:invitation_id>/", views.open_invitation, name="open"),
    path("account/", views.account, name="account"),
    path("account/delete/", views.account_delete, name="account_delete"),
]
