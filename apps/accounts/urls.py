from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("password/", views.change_password, name="change_password"),
    path("password/forgot/", views.forgot_password, name="forgot_password"),
    path("password/reset/<str:token>/", views.reset_password, name="reset"),
    path("invite/<str:token>/", views.accept_invite, name="accept_invite"),
    path("profile/", views.profile, name="profile"),
    path("users/", views.user_list, name="user_list"),
    path("users/invite/", views.user_invite, name="user_invite"),
    path("users/<uuid:pk>/action/", views.user_action, name="user_action"),
    path("users/invites/<uuid:pk>/revoke/", views.invite_revoke, name="invite_revoke"),
]
