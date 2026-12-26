"""Staff screens for bookings and payments.

Bookings and payments change only through booking_services, under row locks, so these screens are read-only.
The one exception is writing down a refund: open a payment that needs one, enter the gateway's reference, save.
"""

from django.contrib import admin, messages
from rest_framework.exceptions import APIException

from . import booking_services
from .models import Booking, BookingSeat, Payment


class ReadOnlyMixin:
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class BookingSeatInline(ReadOnlyMixin, admin.TabularInline):
    model = BookingSeat
    extra = 0
    fields = ("seat_label", "seat_class", "price_pkr", "active")


class PaymentInline(ReadOnlyMixin, admin.TabularInline):
    model = Payment
    extra = 0
    fields = ("provider_ref", "status", "amount_pkr", "received_pkr", "refund_status", "created_at")
    readonly_fields = ("created_at",)
    show_change_link = True


@admin.register(Booking)
class BookingAdmin(ReadOnlyMixin, admin.ModelAdmin):
    list_display = ("id", "user", "run", "status", "total_pkr", "created_at")
    list_select_related = ("user", "run__train")
    list_filter = ("status",)
    search_fields = ("=id", "=user__email")
    ordering = ("-created_at",)
    show_full_result_count = False
    inlines = [BookingSeatInline, PaymentInline]


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("provider_ref", "status", "amount_pkr", "received_pkr", "refund_status", "created_at")
    list_filter = ("refund_status", "status")
    search_fields = ("=provider_ref", "=booking__id", "=refund_reference")
    ordering = ("-created_at",)
    show_full_result_count = False
    fields = (
        "booking",
        "provider",
        "provider_ref",
        "status",
        "amount_pkr",
        "received_pkr",
        "refund_status",
        "refund_reference",
        "refunded_at",
        "payload",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        if obj is not None and obj.refund_status == Payment.RefundStatus.REQUIRED:
            return tuple(name for name in self.fields if name != "refund_reference")
        return self.fields

    def save_model(self, request, obj, form, change):
        # Never obj.save(): the form may be older than the row, and the booking has to follow.
        if "refund_reference" not in form.changed_data:
            return
        try:
            booking_services.record_refund(obj.pk, form.cleaned_data["refund_reference"])
        except APIException as exc:
            self.message_user(request, f"The refund was not recorded: {exc.detail}", messages.ERROR)
