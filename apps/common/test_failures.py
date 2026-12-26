"""What clients see when something breaks, and how a request is traced through the logs."""

import json
import logging
import sys
import time

import pytest
from django.db import InterfaceError, OperationalError
from django.test import Client, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.waitroom import passes

from . import request_id
from .logs import JSONFormatter, RequestIDFilter
from .redis import reset_redis_client
from .test_exceptions import call


@pytest.mark.parametrize("error", [OperationalError, InterfaceError])
def test_a_database_outage_is_a_503_without_details(error):
    response = call(error("connection to server at 10.0.0.5 failed: query_wait_timeout"))
    assert response.status_code == 503
    assert response["Retry-After"] == "5"
    assert response.data["error"]["code"] == "unavailable"
    assert "10.0.0.5" not in str(response.data)


def test_unknown_api_urls_use_the_error_envelope(client):
    response = client.get("/api/nope/")
    assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")
    assert client.get("/nope/")["Content-Type"].startswith("text/html")


def test_a_bad_host_header_uses_the_error_envelope(client):
    response = client.get("/api/nope", HTTP_HOST="evil.example.com")
    assert (response.status_code, response.json()["error"]["code"]) == (400, "bad_request")


def test_a_crash_outside_the_api_views_uses_the_error_envelope(monkeypatch):
    def crash(*args):
        raise RuntimeError("secret detail")

    monkeypatch.setattr("apps.common.health.get_readiness", crash)
    response = Client(raise_request_exception=False).get("/api/health/ready/")
    assert (response.status_code, response.json()["error"]["code"]) == (500, "server_error")
    assert b"secret" not in response.content


@pytest.fixture
def dead_redis(settings):
    settings.REDIS_URL = "redis://127.0.0.1:1/0"
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": settings.REDIS_URL,
        }
    }
    reset_redis_client()
    yield
    reset_redis_client()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/catalog/runs/1/seats/"),
        ("get", "/api/waitroom/1/status/"),
        ("post", "/api/waitroom/1/join/"),
        ("get", "/api/waitroom/1/me/"),
        ("get", "/api/holds/1/"),
        ("post", "/api/holds/1/"),
        ("post", "/api/bookings/"),
        ("post", "/api/auth/login/"),
    ],
)
def test_without_redis_every_endpoint_answers_503(dead_redis, method, path):
    token = AccessToken()
    token["user_id"] = user_id = "2f1c7f0e-7d1c-4b36-9b57-0f2f6f8f7f11"
    api = APIClient()
    if not path.startswith("/api/auth/"):
        waitroom_pass = passes.issue_pass(user_id, 1, time.time() + 600)
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}", HTTP_X_WAITROOM_PASS=waitroom_pass)
    response = getattr(api, method)(path, format="json")
    assert response.status_code == 503, response.content
    assert response["Retry-After"] == "5"
    assert "127.0.0.1" not in response.content.decode()


def test_every_response_carries_a_request_id(client):
    given = client.get("/api/health/live/", HTTP_X_REQUEST_ID="abc123-from-nginx")
    assert given["X-Request-ID"] == "abc123-from-nginx"
    made = client.get("/api/health/live/")["X-Request-ID"]
    assert len(made) == 32
    replaced = client.get("/api/health/live/", HTTP_X_REQUEST_ID='x" level=ERROR forged')
    assert "forged" not in replaced["X-Request-ID"]
    assert request_id.current() == "-"


def test_json_logs_hold_one_escaped_object_per_line():
    try:
        raise ValueError("boom")
    except ValueError:
        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "a %s", ("b\nforged",), sys.exc_info())
    token = request_id._current.set("req-12345678")
    try:
        RequestIDFilter().filter(record)
    finally:
        request_id._current.reset(token)
    line = JSONFormatter().format(record)
    entry = json.loads(line)
    assert "\n" not in line
    assert entry["message"] == "a b\nforged"
    assert entry["request_id"] == "req-12345678"
    assert "ValueError: boom" in entry["exception"]


@override_settings(DEBUG=False)
def test_the_metrics_page_has_one_url_only(client, db):
    assert client.get("/internal/metrics").status_code == 200
    assert client.get("/internal/metrics", HTTP_X_FORWARDED_FOR="1.2.3.4").status_code == 404
