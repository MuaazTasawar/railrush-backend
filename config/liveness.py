"""Heartbeat files for the health checks of the Celery containers.

Asking a worker with "celery inspect ping" starts a whole second application every time. Instead the worker and
beat touch a file while they are working, and the health check only looks at how old it is:

  * the worker touches it with every heartbeat it sends to the broker (every 2 seconds while connected), and
  * beat touches it on every pass of its scheduling loop.

Nothing is written unless LIVENESS_FILE is set, which docker-compose.yml does.
"""

import os
from pathlib import Path

from celery.beat import PersistentScheduler
from celery.signals import heartbeat_sent

# Beat sleeps until the next task is due, but never longer than this between two passes.
MAX_LOOP_SECONDS = 15


def touch(**kwargs):
    path = os.environ.get("LIVENESS_FILE")
    if path:
        Path(path).touch()


heartbeat_sent.connect(touch)


class LiveScheduler(PersistentScheduler):
    max_interval = MAX_LOOP_SECONDS

    def tick(self, *args, **kwargs):
        delay = super().tick(*args, **kwargs)
        touch()
        return delay
