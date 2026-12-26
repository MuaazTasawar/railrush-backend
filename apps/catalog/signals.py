"""Drop cached schedules and layouts as soon as staff change a run, train or coach.

Without this, a cancelled run could keep selling until the caches expire (up to a minute).
"""

import logging

from django.core.cache import cache
from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .cachekeys import run_info_key, run_layout_key
from .models import Coach, TrainRun

logger = logging.getLogger(__name__)


def _forget(run_ids):
    keys = [key(run_id) for run_id in run_ids for key in (run_info_key, run_layout_key)]
    if not keys:
        return
    try:
        cache.delete_many(keys)
    except Exception:
        # The catalog change is already committed; the caches expire by themselves within a minute.
        logger.warning("catalog.cache_invalidation_failed runs=%s", len(run_ids), exc_info=True)


@receiver([post_save, post_delete], sender=TrainRun)
def run_changed(sender, instance, **kwargs):
    run_id = instance.pk
    transaction.on_commit(lambda: _forget([run_id]))


@receiver([post_save, post_delete], sender=Coach)
def coach_changed(sender, instance, **kwargs):
    train_id = instance.train_id
    transaction.on_commit(
        lambda: _forget(list(TrainRun.objects.filter(train_id=train_id).values_list("pk", flat=True)))
    )
