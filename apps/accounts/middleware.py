"""Session guard for staff (ACC-04, ACC-06).

- Session carries the user's auth_version; a password, role or status change bumps it, so every
  existing session ends on its next request.
- Idle timeout (STAFF_IDLE_MINUTES) on top of the 8-hour absolute session.
- A user with must_change_password can only reach the change-password page and sign-out.
"""
from __future__ import annotations

import time

from django.conf import settings
from django.contrib.auth import logout
from django.db import connection
from django.shortcuts import redirect
from django.urls import reverse

SESSION_VERSION_KEY = "_pmx_auth_version"
SESSION_SEEN_KEY = "_pmx_last_seen"
SESSION_ROLE_KEY = "_pmx_role"

OPEN_PATH_PREFIXES = ("/static/", "/health", "/media/s/", "/i18n/", "/t/", "/candidate", "/internal/")


class StaffSessionGuardMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        tenant = getattr(connection, "tenant", None)
        if tenant is None or tenant.schema_name == "public":
            return self.get_response(request)
        user = request.user
        if user.is_authenticated:
            sess = request.session
            now = int(time.time())
            last_seen = sess.get(SESSION_SEEN_KEY, now)
            if (
                sess.get(SESSION_VERSION_KEY) != user.auth_version
                or sess.get(SESSION_ROLE_KEY) != user.role
                or now - last_seen > settings.STAFF_IDLE_MINUTES * 60
            ):
                logout(request)
                if request.headers.get("HX-Request"):
                    from django.http import HttpResponse

                    resp = HttpResponse(status=204)
                    resp["HX-Redirect"] = reverse("accounts:login")
                    return resp
                return redirect(f"{reverse('accounts:login')}?expired=1")
            sess[SESSION_SEEN_KEY] = now
            if user.must_change_password and not request.path.startswith(OPEN_PATH_PREFIXES):
                allowed = {reverse("accounts:change_password"), reverse("accounts:logout")}
                if request.path not in allowed:
                    return redirect("accounts:change_password")
        return self.get_response(request)


def bind_session(request, user) -> None:
    request.session[SESSION_VERSION_KEY] = user.auth_version
    request.session[SESSION_ROLE_KEY] = user.role
    request.session[SESSION_SEEN_KEY] = int(time.time())
