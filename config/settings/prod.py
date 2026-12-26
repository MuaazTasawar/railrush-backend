# ruff: noqa: F403, F405
"""Production settings. Fails closed: missing required env vars stop startup."""

from django.core.exceptions import ImproperlyConfigured

from .base import *

DEBUG = False
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS")  # required, no default
LOGGING["handlers"]["console"]["formatter"] = env("LOG_FORMAT", default="json")
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# TLS terminates at Nginx, which forwards X-Forwarded-Proto.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
SECURE_REDIRECT_EXEMPT = [r"^api/health/", r"^internal/"]  # container health checks and metrics scrapes

# WhiteNoise serves the admin's static files, collected into the image at build time, with cache-safe names.
MIDDLEWARE.insert(
    MIDDLEWARE.index("django.middleware.security.SecurityMiddleware") + 1,
    "whitenoise.middleware.WhiteNoiseMiddleware",
)
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = False

# HSTS preload is a near-irreversible public commitment; enable it deliberately, not by default.
SILENCED_SYSTEM_CHECKS = ["security.W021"]


def _require_strong(name, value, min_length):
    """Refuse to start with a placeholder from .env.example or a key short enough to guess."""
    if value.startswith("change-me") or len(value) < min_length:
        raise ImproperlyConfigured(f"{name} must be a random value of at least {min_length} characters.")


_require_strong("DJANGO_SECRET_KEY", SECRET_KEY, 50)
_require_strong("JWT_SIGNING_KEY", JWT_SIGNING_KEY, 50)
if PAYMENT_WEBHOOK_SECRET:  # without one, every webhook is refused, which is safe
    _require_strong("PAYMENT_WEBHOOK_SECRET", PAYMENT_WEBHOOK_SECRET, 32)
if PAYMENT_WEBHOOK_SECRET_PREVIOUS:
    _require_strong("PAYMENT_WEBHOOK_SECRET_PREVIOUS", PAYMENT_WEBHOOK_SECRET_PREVIOUS, 32)

# The mock gateway takes no money. A real deployment has to say out loud that this is what it wants.
if PAYMENT_PROVIDER == "mock" and not env.bool("PAYMENT_ALLOW_MOCK", default=False):
    raise ImproperlyConfigured(
        "PAYMENT_PROVIDER is 'mock', which takes no money. Configure a real gateway, or set "
        "PAYMENT_ALLOW_MOCK=true for a demo or test environment."
    )
