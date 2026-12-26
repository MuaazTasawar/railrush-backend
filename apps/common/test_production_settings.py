"""Production settings must refuse to start with unsafe values. Each case loads them in a new process."""

import os
import subprocess
import sys

import pytest
from django.conf import settings

STRONG = "k9" * 30
SAFE = {
    "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    "DJANGO_SECRET_KEY": STRONG,
    "DJANGO_ALLOWED_HOSTS": "railrush.example.com",
    "DATABASE_URL": "sqlite:///:memory:",
    "JWT_SIGNING_KEY": "",
    "PAYMENT_PROVIDER": "mock",
    "PAYMENT_ALLOW_MOCK": "true",
    "PAYMENT_WEBHOOK_SECRET": STRONG,
    "PAYMENT_WEBHOOK_SECRET_PREVIOUS": "",
}


def load(**changes):
    return subprocess.run(
        [sys.executable, "-c", "import django; django.setup()"],
        env={**os.environ, **SAFE, **changes},
        cwd=settings.BASE_DIR,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_safe_values_start():
    result = load()
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DJANGO_SECRET_KEY", "change-me-generate-a-long-random-string-" + STRONG),
        ("DJANGO_SECRET_KEY", "short"),
        ("JWT_SIGNING_KEY", "short"),
        ("PAYMENT_WEBHOOK_SECRET", "change-me-generated-by-bootstrap"),
        ("PAYMENT_ALLOW_MOCK", "false"),
    ],
)
def test_unsafe_values_stop_startup(name, value):
    result = load(**{name: value})
    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    if name != "PAYMENT_ALLOW_MOCK":
        assert value not in result.stderr.splitlines()[-1]
