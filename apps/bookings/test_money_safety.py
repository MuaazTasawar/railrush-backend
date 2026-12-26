# ruff: noqa: F811
"""Seat limits across bookings, refunds, cancelled runs and the staff screens."""

import importlib
import threading
import uuid

import pytest
from django.apps import apps as django_apps
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.urls import reverse

from apps.accounts.models import User
from apps.catalog.models import TrainRun
from apps.common.exceptions import Conflict

from . import booking_services as services
from . import booking_tasks as tasks
from . import gateway, holds, seatmap
from .models import Booking, BookingSeat, Payment

# Shared fixtures and helpers of the booking tests.
from .test_bookings import (  # noqa: F401
    _webhook_secret,
    active_labels,
    book,
    event,
    hold,
    make_payment,
    post_webhook,
    run,
    seed,
)

NEEDED = Payment.RefundStatus.REQUIRED

# ---------------------------------------------------------------- seat limit


def test_booking_and_holding_again_cannot_collect_more_seats(
    api, headers, redis_client, run, make_user, hold, book
):
    user = make_user(1)
    hold(user, run, ["1-1A", "1-1B", "1-1C"])
    assert book(user, run, "first-key-0001").status_code == 201
    too_many = api.post(
        f"/api/holds/{run.id}/", {"seats": ["1-2A", "1-2B"]}, format="json", **headers(user, run)
    )
    assert too_many.status_code == 409
    assert too_many.json()["error"]["code"] == "hold_limit_reached"
    hold(user, run, ["1-2A"])
    assert book(user, run, "second-key-0001").status_code == 201
    assert seatmap.seats_owned(run.id, user.id) == 4


def test_the_limit_is_checked_again_when_booking(monkeypatch, run, make_user, seed):
    user = make_user(1)
    seed(user, run, ("1-1A", "1-1B", "1-1C"))
    monkeypatch.setattr(holds, "holds_for_user", lambda *a: {"1-2A": 1.0, "1-2B": 1.0})
    with pytest.raises(Conflict):
        services.create_booking(user, run.id, "limit-key-0001")
    assert Booking.objects.count() == 1


def test_a_cancelled_booking_gives_the_allowance_back(run, make_user, seed):
    user = make_user(1)
    booking = seed(user, run, ("1-1A", "1-1B", "1-1C", "1-1D"))
    assert seatmap.seats_owned(run.id, user.id) == 4
    services.cancel_booking(user, booking.id)
    assert seatmap.seats_owned(run.id, user.id) == 0


@pytest.mark.django_db(transaction=True)
def test_racing_bookings_cannot_pass_the_limit(monkeypatch, run, make_user):
    if connection.vendor != "postgresql":
        pytest.skip("The race needs real row-level concurrency (PostgreSQL).")
    user = make_user(1)
    seats = iter([("1-1A", "1-1B", "1-1C"), ("1-2A", "1-2B", "1-2C"), ("1-3A", "1-3B", "1-3C")])
    mine = threading.local()
    monkeypatch.setattr(holds, "holds_for_user", lambda *a: dict.fromkeys(mine.seats, 1.0))
    monkeypatch.setattr(holds, "release", lambda *a: [])
    barrier = threading.Barrier(3)
    outcomes = []

    def attempt(labels):
        mine.seats = labels
        try:
            barrier.wait(timeout=15)
            services.create_booking(user, run.id, uuid.uuid4().hex)
            outcomes.append("booked")
        except Conflict:
            outcomes.append("refused")
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt, args=(next(seats),)) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(outcomes) == ["booked", "refused", "refused"]
    assert seatmap.seats_owned(run.id, user.id) == 3


# ---------------------------------------------------------------- refunds


def test_a_double_charge_is_refunded_and_the_booking_stands(api, run, make_user, seed):
    booking = seed(make_user(1), run)
    first, second = make_payment(booking), make_payment(booking)
    assert post_webhook(api, event(first)).json()["result"] == "confirmed"
    assert post_webhook(api, event(second)).json()["result"] == "duplicate_charge"
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.refund_status == Payment.RefundStatus.NONE
    assert second.refund_status == NEEDED
    services.record_refund(second.id, "RF-1")
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CONFIRMED


def test_a_wrong_amount_has_to_be_refunded(api, run, make_user, seed):
    payment = make_payment(seed(make_user(1), run))
    raw = event(payment, amount=1)
    assert post_webhook(api, raw).status_code == 400
    # The gateway retries after the 400: nothing changes.
    assert post_webhook(api, raw).json()["result"] == "duplicate"
    payment.refresh_from_db()
    assert (payment.status, payment.received_pkr, payment.refund_status) == ("failed", 1, NEEDED)


def test_a_success_after_a_failure_is_not_lost(api, run, make_user, seed):
    booking = seed(make_user(1), run)
    payment = make_payment(booking)
    assert post_webhook(api, event(payment, status="failed")).json()["result"] == "failed"
    assert post_webhook(api, event(payment)).json()["result"] == "confirmed"
    # A failure that arrives after the success changes nothing.
    assert post_webhook(api, event(payment, status="failed")).json()["result"] == "duplicate"
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CONFIRMED


def test_recording_the_refund_closes_the_booking_once(api, run, make_user, seed):
    booking = seed(make_user(1), run, status=Booking.Status.CANCELLED)
    payment = make_payment(booking)
    post_webhook(api, event(payment))
    with pytest.raises(Conflict):
        services.record_refund(payment.id, "   ")
    services.record_refund(payment.id, " RF-9 ")
    booking.refresh_from_db()
    payment.refresh_from_db()
    assert booking.status == Booking.Status.REFUNDED
    assert payment.refund_reference == "RF-9" and payment.refunded_at is not None
    with pytest.raises(Conflict):
        services.record_refund(payment.id, "RF-10")


def test_the_database_refuses_a_refund_without_a_reference(run, make_user, seed):
    payment = make_payment(seed(make_user(1), run))
    with pytest.raises(IntegrityError), transaction.atomic():
        Payment.objects.filter(pk=payment.pk).update(refund_status="refunded")


def test_the_backfill_finds_refunds_that_were_already_due(run, make_user, seed):
    due = make_payment(seed(make_user(1), run, ("1-1A",), status=Booking.Status.REFUND_REQUIRED))
    twice = seed(make_user(2), run, ("1-1B",), status=Booking.Status.CONFIRMED)
    kept, extra = make_payment(twice), make_payment(twice)
    for payment in (due, kept, extra):
        payment.status = Payment.Status.SUCCEEDED
        payment.save()
    importlib.import_module("apps.bookings.migrations.0003_backfill_refunds").backfill(django_apps, None)
    for payment in (due, kept, extra):
        payment.refresh_from_db()
    assert [due.refund_status, kept.refund_status, extra.refund_status] == [NEEDED, "none", NEEDED]
    assert kept.received_pkr == kept.amount_pkr


# ---------------------------------------------------------------- cancelled runs


def test_cancelling_a_run_closes_its_bookings(api, run, make_user, seed):
    unpaid = seed(make_user(1), run, ("1-1A",))
    paid = seed(make_user(2), run, ("1-1B",))
    payment = make_payment(paid)
    post_webhook(api, event(payment))
    assert tasks.close_cancelled_runs() == 0
    TrainRun.objects.filter(pk=run.pk).update(status=TrainRun.Status.CANCELLED)
    assert tasks.close_cancelled_runs() == 2
    for row in (unpaid, paid, payment):
        row.refresh_from_db()
    assert unpaid.status == Booking.Status.CANCELLED
    assert paid.status == Booking.Status.REFUND_REQUIRED
    assert payment.refund_status == NEEDED
    assert not BookingSeat.objects.filter(active=True).exists()


def test_a_cancelled_run_cannot_be_paid(run, make_user, seed):
    user = make_user(1)
    booking = seed(user, run)
    TrainRun.objects.filter(pk=run.pk).update(status=TrainRun.Status.CANCELLED)
    with pytest.raises(Conflict):
        services.start_payment(user, booking.id)
    assert Payment.objects.count() == 0


def test_a_stale_cache_cannot_sell_a_cancelled_run(monkeypatch, run, make_user):
    seatmap.get_layout(run.id)
    TrainRun.objects.filter(pk=run.pk).update(status=TrainRun.Status.CANCELLED)
    monkeypatch.setattr(holds, "holds_for_user", lambda *a: {"1-1A": 1.0})
    with pytest.raises(Conflict):
        services.create_booking(make_user(1), run.id, "stale-key-0001")
    assert Booking.objects.count() == 0


def test_staff_changes_drop_the_cached_layout(run, django_capture_on_commit_callbacks):
    assert seatmap.get_layout(run.id).cancelled is False
    run.status = TrainRun.Status.CANCELLED
    with django_capture_on_commit_callbacks(execute=True):
        run.save()
    assert seatmap.get_layout(run.id).cancelled is True
    coach = run.train.coaches.first()
    coach.rows = 9
    with django_capture_on_commit_callbacks(execute=True):
        coach.save()
    assert seatmap.get_layout(run.id).coaches[0].rows == 9


def test_a_cache_outage_does_not_break_staff_edits(
    run, monkeypatch, django_capture_on_commit_callbacks
):
    def down(keys):
        raise ConnectionError("cache is down")

    monkeypatch.setattr(cache, "delete_many", down)
    with django_capture_on_commit_callbacks(execute=True):
        run.save()


def test_a_deactivated_account_cannot_book(monkeypatch, run, make_user):
    user = make_user(1)
    User.objects.filter(pk=user.pk).update(is_active=False)
    monkeypatch.setattr(holds, "holds_for_user", lambda *a: {"1-1A": 1.0})
    with pytest.raises(Exception, match="no longer available"):
        services.create_booking(user, run.id, "inactive-key-01")


def test_expiry_drains_more_than_one_batch(monkeypatch):
    left = [500, 500, 7, 0, 99]
    monkeypatch.setattr(services, "expire_pending", lambda at: left.pop(0))
    assert tasks.expire_pending_bookings() == 1007


# ---------------------------------------------------------------- staff screens


@pytest.fixture
def staff(client, db):
    client.force_login(User.objects.create_superuser(email="staff@example.com"))
    return client


def test_staff_can_read_but_not_edit_bookings(staff, run, make_user, seed):
    booking = seed(make_user(1), run)
    url = reverse("admin:bookings_booking_change", args=[booking.pk])
    assert staff.get(reverse("admin:bookings_booking_changelist")).status_code == 200
    assert staff.get(url).status_code == 200
    assert staff.post(url, {"status": "confirmed"}).status_code == 403
    booking.refresh_from_db()
    assert booking.status == Booking.Status.PENDING_PAYMENT


def test_staff_record_a_refund_on_the_payment_screen(staff, api, run, make_user, seed):
    booking = seed(make_user(1), run, status=Booking.Status.CANCELLED)
    payment = make_payment(booking)
    post_webhook(api, event(payment))
    url = reverse("admin:bookings_payment_change", args=[payment.pk])
    assert staff.post(url, {"refund_reference": "RF-77", "status": "initiated"}).status_code == 302
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert (payment.refund_status, payment.refund_reference) == ("refunded", "RF-77")
    assert payment.status == Payment.Status.SUCCEEDED
    assert booking.status == Booking.Status.REFUNDED
    # Once recorded, the reference is read-only.
    staff.post(url, {"refund_reference": "RF-78"})
    payment.refresh_from_db()
    assert payment.refund_reference == "RF-77"


# ---------------------------------------------------------------- webhook secret rotation


def test_the_previous_webhook_secret_works_only_while_it_is_set(api, settings, run, make_user, seed):
    payment = make_payment(seed(make_user(1), run))
    raw = event(payment)
    signature = gateway.sign("the-old-secret", raw)
    assert post_webhook(api, raw, signature).status_code == 400
    settings.PAYMENT_WEBHOOK_SECRET_PREVIOUS = "the-old-secret"  # pragma: allowlist secret
    assert post_webhook(api, raw, signature).json()["result"] == "confirmed"
