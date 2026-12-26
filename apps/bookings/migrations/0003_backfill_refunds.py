"""Mark the refunds that were already due before refunds were tracked per payment."""

from django.db import migrations
from django.db.models import F


def backfill(apps, schema_editor):
    Booking = apps.get_model("bookings", "Booking")
    Payment = apps.get_model("bookings", "Payment")
    paid = Payment.objects.filter(status="succeeded")
    paid.filter(received_pkr__isnull=True).update(received_pkr=F("amount_pkr"))
    paid.filter(booking__status="refund_required", refund_status="none").update(refund_status="required")

    # Confirmed bookings that were paid more than once: the first payment confirmed the booking.
    seen = set()
    extra = []
    rows = (
        paid.filter(booking__in=Booking.objects.filter(status="confirmed"), refund_status="none")
        .order_by("booking_id", "updated_at")
        .values_list("pk", "booking_id")
    )
    for payment_id, booking_id in rows.iterator():
        if booking_id in seen:
            extra.append(payment_id)
        seen.add(booking_id)
    for start in range(0, len(extra), 500):
        Payment.objects.filter(pk__in=extra[start : start + 500]).update(refund_status="required")


class Migration(migrations.Migration):
    dependencies = [("bookings", "0002_refund_tracking")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
