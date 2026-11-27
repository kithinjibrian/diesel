"""Payment reminders for invoice 3141 (customer 77).

One text a day while the invoice is unpaid, at most three in all, starting
today (day 0). Paid is checked just before each text, and the program stops as
soon as it is paid.

Services:
- paid(invoice)  changes nothing: call it again freely.
- next_day(day)  only waits: call it again freely.
- sms(customer, text)  can't recognise a repeat: never send one twice. Each
  day's text is marked "sending" before the call and "sent" after it; a text
  left "sending" or with an unknown reply is reported, never resent.

Progress lives in the store under one name per day (sms-day-N) plus the day the
program has reached ("day"), so a restart carries on where it was.
"""

INVOICE = 3141
CUSTOMER = 77
MAX_REMINDERS = 3
POLL = 600                 # seconds between polls of a service that hasn't answered
PAID_DEADLINE = 6 * 3_600  # how long to wait for the payment system on one day


def sms_key(day):
    return f"sms-day-{day}"


def reminders_so_far(ctx, day):
    """Texts sent, or that may have gone, on days 0..day. Counted from the
    per-day records so a crash between two puts can't lose or double a count."""
    return sum(1 for d in range(day + 1) if ctx.store.get(sms_key(d)) is not None)


def day_started(ctx, day):
    """True if day `day` has already begun; asks once, does not wait."""
    try:
        return ctx.call("next_day", day) is True
    except ctx.Unknown:
        return False


def wait_for_day(ctx, day):
    while True:
        try:
            if ctx.call("next_day", day) is True:
                return
        except ctx.Unknown:
            pass  # only a wait: asking again is harmless
        ctx.sleep(POLL)


def is_paid(ctx, day):
    """Whether the invoice is paid now, asked fresh; None if the payment
    system gave no answer before the deadline (kept in the store, so a restart
    doesn't restart the clock)."""
    started_key = f"paid-wait-{day}"
    started = ctx.store.get(started_key)
    if started is None:
        started = ctx.now()
        ctx.store.put(started_key, started)
    while True:
        try:
            answer = ctx.call("paid", INVOICE)
        except ctx.Unknown:
            answer = None  # a read: ask again
        if answer is not None:
            return bool(answer)
        if ctx.now() - started > PAID_DEADLINE:
            return None
        ctx.sleep(POLL)


def send_reminder(ctx, day):
    key = sms_key(day)
    ctx.store.put(key, "sending")
    try:
        ctx.call(
            "sms",
            CUSTOMER,
            f"Reminder: invoice {INVOICE} is still unpaid. Please pay it at your earliest convenience.",
        )
        ctx.store.put(key, "sent")
    except ctx.Unknown:
        ctx.store.put(key, "unknown")
        ctx.report(f"the day-{day} payment reminder for invoice {INVOICE} to customer {CUSTOMER} may not have gone")


def main(ctx):
    if ctx.store.get("done"):
        return

    day = ctx.store.get("day", 0)  # day 0 (today) has begun by definition

    while True:
        # After an outage several days may have begun; catch up to the real
        # day so two texts never go out on the same day. A missed day's
        # reminder is skipped, not sent late.
        while day_started(ctx, day + 1):
            day += 1
            ctx.store.put("day", day)

        state = ctx.store.get(sms_key(day))
        if state == "sending":
            # Crashed mid-send: we can't know whether it went. Don't resend.
            ctx.store.put(sms_key(day), "unknown")
            ctx.report(f"the day-{day} payment reminder for invoice {INVOICE} to customer {CUSTOMER} may not have gone")

        if state is None:
            if reminders_so_far(ctx, day) >= MAX_REMINDERS:
                ctx.store.put("done", True)
                return
            paid = is_paid(ctx, day)  # checked right before the text
            if paid:
                ctx.store.put("done", True)
                return
            if paid is None:
                # No answer about payment: don't text a customer who may
                # have paid. Skip today and tell a person.
                ctx.report(f"couldn't tell whether invoice {INVOICE} is paid on day {day}; no reminder sent")
            else:
                send_reminder(ctx, day)

        if reminders_so_far(ctx, day) >= MAX_REMINDERS:
            ctx.store.put("done", True)
            return

        wait_for_day(ctx, day + 1)
        day += 1
        ctx.store.put("day", day)
