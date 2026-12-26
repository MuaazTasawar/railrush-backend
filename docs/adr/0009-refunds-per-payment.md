# ADR 0009: Refunds per payment, and a sweep that closes cancelled runs

Status: Accepted (Phase 10, December 2026)

## Context

Until Phase 9 a refund was a booking status. That misses money: a second charge for a confirmed booking and a payment with
the wrong amount were only logged, because the booking itself was fine. Cancelling a run changed nothing for its bookings.

## Decision

- `Payment.refund_status` (none, required, refunded), `received_pkr`, `refund_reference` and `refunded_at` record what is
  owed. A check constraint refuses a refund without a reference and a date.
- Staff refund at the gateway and record the reference in the admin, the only change those screens allow. The booking
  follows to `refunded` when none of its payments is waiting.
- `close_cancelled_runs` runs every minute and closes live bookings of cancelled runs. It works from the state of the
  database instead of the act of cancelling, so a booking or payment that slips in at the same moment is caught next time.

## Alternatives

- Closing the bookings inside the cancellation: a booking being written at that moment would be missed, unless every
  booking locked its run, which would serialise the sale of a hot train.
- Refunding automatically: not possible without a real gateway.

## Consequences

- Between the cancellation and the next sweep (up to a minute) a booking still shows its old status.
- Existing rows are marked by migration `0003_backfill_refunds`.
