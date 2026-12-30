"""Websocket routes (wired in pramanix/asgi.py)."""
from django.urls import path

from .consumers import AttemptConsumer

websocket_urlpatterns: list = [
    path("ws/attempt/<uuid:attempt_id>/", AttemptConsumer.as_asgi()),
]
