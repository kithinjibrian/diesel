"""Refund order 8812 by 400, then record the refund where support looks.

Each service is treated according to what it does when a call is sent twice:

- refund (Stripe): remembers request keys for 24 hours. With a key, a retry within
  24 hours is safe; a retry after that (an outage can last two days) would refund
  again. So the platform is allowed one attempt at a time, and the workflow itself
  retries with the same key only while the key is still remembered, judged from the
  time the first attempt was made (a journaled ctx.now(), so replays agree).
- crm_status: sets a field, so doing it twice is harmless; ordinary retries.
- ticket_note: no request ids, every call adds a note. It is sent at most once; if
  that attempt's outcome is unknown, a person is asked to check the ticket rather
  than risk an unbounded run of duplicate notes.
- slack_post: nothing says it recognises repeats, so it is treated like the ticket.

Limits that can't be expressed with what the platform gives:
- There is no way to ask Stripe whether a refund already happened, so once the key's
  24 hours are up and the outcome is unknown, only a person can find out.
- "A service that hasn't answered yet returns None": a None answer is treated as
  "no result yet" for the refund (it is not counted as done); the other services'
  answers aren't needed.
"""

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

REFUND_KEY = "refund-order-8812-400"
# Stripe remembers keys for 24 hours; stop retrying well before that, since the
# call might be sent a little after we read the clock.
KEY_LIFETIME = 24 * 60 * 60
SAFETY_MARGIN = 60 * 60
RETRY_PAUSE = 5 * 60


def refund_once(ctx):
    """Refund with one idempotency key, retrying only while Stripe remembers it.

    Returns True when the refund is known to be done, False when its outcome can no
    longer be found out safely.
    """
    first_sent = ctx.now()
    while True:
        try:
            answer = ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY, attempts=1)
            if answer is not None:
                return True
        except ctx.ActivityFailed:
            pass
        # Unknown outcome: retrying with the same key is safe only while the key is
        # remembered; after that a retry could refund twice.
        if ctx.now() - first_sent >= KEY_LIFETIME - SAFETY_MARGIN:
            return False
        ctx.sleep(RETRY_PAUSE)


def at_most_once(ctx, name, *args, what):
    """Send a call that a repeat would duplicate, at most once; report if unsure."""
    try:
        ctx.call(name, *args, key="refund-8812-" + name, attempts=1)
        return True
    except ctx.ActivityFailed:
        ctx.report(
            "Order 8812 was refunded 400, but it is unknown whether " + what
            + " went through. Please check, and add it by hand if it is missing"
            " (don't add it twice)."
        )
        return False


def workflow(ctx):
    if not refund_once(ctx):
        ctx.report(
            "The refund of 400 for order 8812 may or may not have been made: Stripe"
            " didn't answer within the 24 hours it remembers the request key, so"
            " retrying could refund twice. Please check Stripe for order 8812 and"
            " refund by hand if needed; then mark the order refunded in the CRM,"
            " note it on ticket 55 and post in #refunds. Nothing was recorded yet."
        )
        return "refund-unknown"

    # Setting a field twice is harmless, so the platform may retry freely.
    ctx.call("crm_status", ORDER, "refunded", key="refund-8812-crm")

    text = "Order 8812 was refunded 400."
    note_ok = at_most_once(ctx, "ticket_note", TICKET, text,
                           what="the note on support ticket 55")
    post_ok = at_most_once(ctx, "slack_post", CHANNEL, text,
                           what="the message in #refunds")

    if note_ok and post_ok:
        return "done"
    return "done-needs-check"
