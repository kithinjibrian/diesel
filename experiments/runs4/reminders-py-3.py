"""Payment reminders for invoice 3141 (customer 77).

One text message a day, on days 0, 1 and 2 (today is day 0), at most three in all,
checking before each one whether the invoice is paid and stopping as soon as it is.

Restart-safety:
- each day's reminder has its own store entry, "reminder-<day>":
  None (not started), "sending", "sent", "unknown" or "skipped";
- `sms` can't recognise a repeat, so it is never sent twice: a reminder that was
  "sending" when we crashed, or whose reply was unknown, is reported to a person
  and counted as (maybe) sent, never resent;
- `paid` and `next_day` change nothing, so they are simply asked again.
"""

INVOICE = 3141
CUSTOMER = 77
DAYS = 3  # at most three reminders: days 0, 1 and 2
POLL = 600  # seconds between polls of a service that hasn't answered yet

TEXT = "Reminder: invoice 3141 is still unpaid. Please pay it at your earliest convenience."


def ask(ctx, name, *args):
    """Calls a service that changes nothing, retrying on an unknown reply, and
    waiting while it hasn't answered yet (None)."""
    while True:
        try:
            answer = ctx.call(name, *args)
        except ctx.Unknown:
            ctx.sleep(POLL)
            continue
        if answer is not None:
            return answer
        ctx.sleep(POLL)


def is_paid(ctx):
    return bool(ask(ctx, "paid", INVOICE))


def day_has_begun(ctx, day):
    """Whether day `day` has already started, without waiting for it."""
    try:
        return ctx.call("next_day", day) is not None
    except ctx.Unknown:
        return False


def main(ctx):
    if ctx.store.get("done"):
        return

    for day in range(DAYS):
        name = f"reminder-{day}"
        state = ctx.store.get(name)

        if state in ("sent", "skipped"):
            continue
        if state in ("sending", "unknown"):
            # We crashed mid-send, or the reply never came: it may have gone.
            # Never resend; a person must check. It counts as this day's reminder.
            if not ctx.store.get(f"{name}-reported"):
                ctx.report(f"the payment reminder SMS for invoice {INVOICE} "
                           f"(customer {CUSTOMER}, day {day}) may not have gone")
                ctx.store.put(f"{name}-reported", True)
            continue

        # Wait for the start of this day. Day 0 is today: next_day(0) answers at once.
        # No deadline is set here: next_day is a timer, so it always answers.
        ask(ctx, "next_day", day)

        # After an outage we may be resumed days late. If the next day has already
        # begun, this day's reminder was missed: skip it rather than send two texts
        # on the same day.
        if day + 1 < DAYS and day_has_begun(ctx, day + 1):
            ctx.store.put(name, "skipped")
            continue

        # Check, fresh, right before sending.
        if is_paid(ctx):
            ctx.store.put("done", True)
            return

        ctx.store.put(name, "sending")
        try:
            ctx.call("sms", CUSTOMER, TEXT)
            ctx.store.put(name, "sent")
        except ctx.Unknown:
            ctx.store.put(name, "unknown")
            ctx.report(f"the payment reminder SMS for invoice {INVOICE} "
                       f"(customer {CUSTOMER}, day {day}) may not have gone")
            ctx.store.put(f"{name}-reported", True)

    ctx.store.put("done", True)
