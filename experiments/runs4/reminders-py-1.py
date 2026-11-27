"""Payment reminders for invoice 3141 (customer 77).

One text a day, days 0, 1 and 2, at most three in all, each sent only
after checking that the invoice is still unpaid. Stops as soon as it is
paid. Safe to restart at any line: every step's progress is in the store.
"""

INVOICE = 3141
CUSTOMER = 77
MAX_REMINDERS = 3
POLL = 600  # seconds between polls of a service that hasn't answered yet


def wait_for(ctx, name, *args):
    """Call a read-only service until it answers (None means not yet)."""
    while True:
        answer = ctx.call(name, *args)
        if answer is not None:
            return answer
        ctx.sleep(POLL)


def report_once(ctx, flag, message):
    # A restart must not report the same thing again and again.
    if not ctx.store.get(flag):
        ctx.report(message)
        ctx.store.put(flag, True)


def main(ctx):
    if ctx.store.get("done"):
        return

    for day in range(MAX_REMINDERS):
        sms_key = f"reminder-{INVOICE}-day{day}"
        state = ctx.store.get(sms_key)

        if state == "sent":
            continue
        if state is not None:
            # "sending" or "unknown": it may or may not have gone. A text
            # can't recognise a repeat, so never send it again; count it as
            # one of the three and let a person check.
            report_once(
                ctx,
                f"{sms_key}-reported",
                f"the day {day} payment reminder for invoice {INVOICE} "
                f"to customer {CUSTOMER} may not have gone",
            )
            continue

        # Wait for the start of this day. next_day is read-only and
        # always answers in the end, so waiting on it again after a
        # restart is harmless; the day number itself is the deadline.
        if day > 0:
            wait_for(ctx, "next_day", day)

        # Check payment fresh, just before sending: a fact from before a
        # crash or an outage may be stale.
        if wait_for(ctx, "paid", INVOICE):
            ctx.store.put("done", True)
            return

        ctx.store.put(sms_key, "sending")
        try:
            ctx.call(
                "sms",
                CUSTOMER,
                f"Reminder: invoice {INVOICE} is still unpaid. "
                "Please pay it at your earliest convenience.",
            )
            ctx.store.put(sms_key, "sent")
        except ctx.Unknown:
            ctx.store.put(sms_key, "unknown")
            report_once(
                ctx,
                f"{sms_key}-reported",
                f"the day {day} payment reminder for invoice {INVOICE} "
                f"to customer {CUSTOMER} may not have gone",
            )

    # Note: if an outage lasts past a day, the restart sends that day's
    # reminder late (still at most one per day number, at most three in
    # all, each after a fresh paid check) rather than skipping it. The
    # services give no way to tell which day it is now, so a missed day
    # can't be detected and skipped.
    ctx.store.put("done", True)
