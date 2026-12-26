import time

from celery import shared_task

from . import booking_services, holds

# Stop well before the next scheduled run and the task time limit; what is left waits for the next run.
TIME_BUDGET_SECONDS = 25


def _drain(step):
    """Repeat a batched step until it finds nothing more to do or the time budget is spent."""
    deadline = time.monotonic() + TIME_BUDGET_SECONDS
    total = 0
    while time.monotonic() < deadline:
        done = step()
        total += done
        if not done:
            break
    return total


@shared_task(name="apps.bookings.tasks.expire_pending_bookings")
def expire_pending_bookings():
    """Runs every 30 seconds from Celery beat. Safe to run twice at once: rows are locked and skipped."""
    return _drain(lambda: booking_services.expire_pending(holds.now()))


@shared_task(name="apps.bookings.tasks.close_cancelled_runs")
def close_cancelled_runs():
    """Runs every minute from Celery beat: closes live bookings of runs that staff cancelled."""
    return _drain(booking_services.close_cancelled_runs)
