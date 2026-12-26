"""Celery application. Defaults to prod settings; override with DJANGO_SETTINGS_MODULE."""
import os

from celery import Celery
from celery.signals import setup_logging

from . import liveness  # noqa: F401  (connects the worker heartbeat)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")

app = Celery("railrush")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@setup_logging.connect
def keep_django_logging(**kwargs):
    """Connecting anything here stops Celery from replacing Django's logging setup (format, request ids)."""
