from __future__ import annotations

from functools import wraps
from urllib.parse import urlencode

from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse


def login_url(next_path: str = "", email: str = "") -> str:
    params = {}
    if next_path:
        params["next"] = next_path
    if email:
        params["email"] = email
    url = reverse("candidate:login")
    return f"{url}?{urlencode(params)}" if params else url


def candidate_required(view):
    """Signed-in candidate (cookie session) or redirect to the OTP sign-in; JSON callers get 401."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if getattr(request, "candidate", None) is None:
            if request.headers.get("Accept", "").startswith("application/json") or request.content_type == \
                    "application/json":
                return JsonResponse({"error": "signin_required"}, status=401)
            return redirect(login_url(request.get_full_path()))
        return view(request, *args, **kwargs)

    return wrapper
