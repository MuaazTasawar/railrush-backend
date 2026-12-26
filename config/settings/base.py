# ruff: noqa: F403, F405
"""Base settings shared by every environment. Anything environment-specific comes from env vars."""

from datetime import timedelta
from pathlib import Path

import environ

from .apps import *

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
_env_file = BASE_DIR / ".env"
if _env_file.exists():
    environ.Env.read_env(_env_file)

# --- Core -------------------------------------------------------------------
SECRET_KEY = env("DJANGO_SECRET_KEY")  # required on purpose: no default, so the app fails closed
# Older keys that still verify waiting-room passes and admin sessions while SECRET_KEY is being rotated.
SECRET_KEY_FALLBACKS = env.list("DJANGO_SECRET_KEY_FALLBACKS", default=[])
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
ADMIN_URL = env("DJANGO_ADMIN_URL", default="admin/")
API_DOCS_ENABLED = env.bool("API_DOCS_ENABLED", default=False)

DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]
THIRD_PARTY_APPS = [
    "rest_framework",
    "drf_spectacular",
    "django_prometheus",
]
INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "django_prometheus.middleware.PrometheusBeforeMiddleware",
    "apps.common.request_id.RequestIDMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_prometheus.middleware.PrometheusAfterMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# --- Database ---------------------------------------------------------------
# Production traffic goes through PgBouncer in transaction-pooling mode (Phase 2),
# so server-side cursors and server-side prepared statements are disabled.
DATABASES = {"default": env.db("DATABASE_URL")}
_db = DATABASES["default"]
_db["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)
_db["CONN_HEALTH_CHECKS"] = True
_db["ATOMIC_REQUESTS"] = False
if "postgresql" in _db["ENGINE"]:
    _db["DISABLE_SERVER_SIDE_CURSORS"] = True
    _db.setdefault("OPTIONS", {})["prepare_threshold"] = None
    _db["OPTIONS"].setdefault("connect_timeout", 5)  # seconds; without it a dead host blocks a thread

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Redis / cache ----------------------------------------------------------
REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
        "OPTIONS": {
            "socket_connect_timeout": 1,  # fail fast instead of hanging a worker
            "socket_timeout": 1,
        },
    }
}

# --- Celery -----------------------------------------------------------------
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default="redis://localhost:6379/1")
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = 60
CELERY_TASK_SOFT_TIME_LIMIT = 45
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = "UTC"
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True

# --- Auth -------------------------------------------------------------------
# PBKDF2 (Django default) is kept deliberately: Argon2's 64 MB-per-hash memory cost
# is dangerous on a small server during a login storm. Logins are throttled per IP.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# A key of its own lets tokens and Django's other signatures be rotated separately.
JWT_SIGNING_KEY = env("JWT_SIGNING_KEY", default="") or SECRET_KEY

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env.int("JWT_ACCESS_MINUTES", default=15)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env.int("JWT_REFRESH_DAYS", default=1)),
    "ROTATE_REFRESH_TOKENS": False,
    "UPDATE_LAST_LOGIN": False,
    "ALGORITHM": "HS256",
    "SIGNING_KEY": JWT_SIGNING_KEY,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

# --- REST framework ---------------------------------------------------------
REST_FRAMEWORK = {
    # Stateless: builds the user from token claims, with no DB query per request.
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTStatelessUserAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "EXCEPTION_HANDLER": "apps.common.exceptions.exception_handler",  # created in Phase 1
    "NUM_PROXIES": env.int("NUM_PROXIES", default=0),
    "DEFAULT_THROTTLE_CLASSES": [
        "apps.common.fast_throttle.FastAnonRateThrottle",
        "apps.common.fast_throttle.FastUserRateThrottle",
        "apps.common.fast_throttle.FastScopedRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("THROTTLE_ANON", default="60/min"),
        "user": env("THROTTLE_USER", default="300/min"),
        "login": env("THROTTLE_LOGIN", default="10/min"),
        "register": env("THROTTLE_REGISTER", default="5/min"),
        "refresh": env("THROTTLE_REFRESH", default="120/min"),
        "waitroom_join": env("THROTTLE_WAITROOM_JOIN", default="20/min"),
        "waitroom_me": env("THROTTLE_WAITROOM_ME", default="120/min"),
        "hold": env("THROTTLE_HOLD", default="30/min"),
    },
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "RailRush API",
    "DESCRIPTION": "Seat-reservation backend built for Eid-rush booking spikes.",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
}

# --- Internationalisation / static -----------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# --- Security defaults (prod.py tightens these further) --------------------
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"

# --- Logging ----------------------------------------------------------------
LOG_LEVEL = env("LOG_LEVEL", default="INFO")
LOG_FORMAT = env("LOG_FORMAT", default="text")  # "json" or "text"; production defaults to json
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "text": {"format": "%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s"},
        "json": {"()": "apps.common.logs.JSONFormatter"},
    },
    "filters": {"request_id": {"()": "apps.common.logs.RequestIDFilter"}},
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": LOG_FORMAT,
            "filters": ["request_id"],
        },
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        "django.security": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}

# --- Catalog ----------------------------------------------------------------
# Search dates are calendar days in this zone; times are returned in UTC.
CATALOG_TIME_ZONE = env("CATALOG_TIME_ZONE", default="Asia/Karachi")
CATALOG_MAX_DAYS_AHEAD = env.int("CATALOG_MAX_DAYS_AHEAD", default=120)

# --- Waiting room -----------------------------------------------------------
# Admissions are spaced 1 / WAITROOM_ADMIT_PER_SECOND seconds apart. A pass is valid for
# WAITROOM_PASS_TTL_SECONDS after the user's own admission time. Joining opens
# WAITROOM_PREQUEUE_SECONDS before booking opens. The rate is tuned in Phase 8.
WAITROOM_ADMIT_PER_SECOND = env.float("WAITROOM_ADMIT_PER_SECOND", default=50.0)
WAITROOM_PASS_TTL_SECONDS = env.int("WAITROOM_PASS_TTL_SECONDS", default=600)
WAITROOM_PREQUEUE_SECONDS = env.int("WAITROOM_PREQUEUE_SECONDS", default=900)
WAITROOM_MAX_QUEUE = env.int("WAITROOM_MAX_QUEUE", default=200000)
WAITROOM_KEY_PREFIX = env("WAITROOM_KEY_PREFIX", default="wr")

# --- Seat holds -------------------------------------------------------------
# A hold keeps a seat for one user while they pay, and expires by itself after HOLD_SECONDS.
HOLD_SECONDS = env.int("HOLD_SECONDS", default=300)
HOLD_MAX_SEATS_PER_USER = env.int("HOLD_MAX_SEATS_PER_USER", default=4)
HOLD_MAX_SEATS_PER_REQUEST = env.int("HOLD_MAX_SEATS_PER_REQUEST", default=4)
HOLD_KEY_PREFIX = env("HOLD_KEY_PREFIX", default="hold")

# --- Bookings and payments --------------------------------------------------
# A booking reserves its seats in the database for this long while the buyer pays.
BOOKING_PAYMENT_SECONDS = env.int("BOOKING_PAYMENT_SECONDS", default=600)
# Seats one account may own on one run, unpaid and confirmed bookings together.
BOOKING_MAX_SEATS_PER_USER = env.int("BOOKING_MAX_SEATS_PER_USER", default=HOLD_MAX_SEATS_PER_USER)
PAYMENT_PROVIDER = env("PAYMENT_PROVIDER", default="mock")
# Shared secret the gateway signs webhooks with (HMAC-SHA256 of the raw body). Empty = webhooks refused.
PAYMENT_WEBHOOK_SECRET = env("PAYMENT_WEBHOOK_SECRET", default="")
# Also accepted while the gateway is being switched to a new secret. Empty at all other times.
PAYMENT_WEBHOOK_SECRET_PREVIOUS = env("PAYMENT_WEBHOOK_SECRET_PREVIOUS", default="")
THROTTLE_BOOKING = env("THROTTLE_BOOKING", default="20/min")
THROTTLE_PAYMENT_WEBHOOK = env("THROTTLE_PAYMENT_WEBHOOK", default="600/min")
# One Redis call per throttle (see apps/common/fast_throttle.py). Set false to use DRF's own cache-based throttles.
FAST_THROTTLES = env.bool("FAST_THROTTLES", default=True)
CELERY_BEAT_SCHEDULE = {
    "expire-pending-bookings": {
        "task": "apps.bookings.tasks.expire_pending_bookings",
        "schedule": 30.0,
        # A run that was not picked up before the next one is due is dropped, so a stopped worker
        # does not come back to a pile of identical tasks.
        "options": {"expires": 30},
    },
    "close-cancelled-runs": {
        "task": "apps.bookings.tasks.close_cancelled_runs",
        "schedule": 60.0,
        "options": {"expires": 60},
    },
}
