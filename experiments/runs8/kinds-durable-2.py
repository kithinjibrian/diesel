"""Refund order 8812 by 400, then record the refund where support looks.

How each service is made safe against "a call runs at least once":

- refund: Stripe deduplicates by request key, but only for 24 hours, and an
  outage can keep the workflow stopped for two days. If the platform resent
  the refund on its own after such an outage, the key would have expired and
  the customer would be refunded twice. So the refund is sent with
  attempts=1 (the platform never resends it by itself), and the workflow
  does its own retries, with the same key, only while it is still well inside
  Stripe's 24-hour window, measured from the journaled time of the first
  attempt. Past that window it stops and asks a person, because nothing
  available here can ask Stripe whether the refund happened.

- crm_status: setting a field to "refunded" is the same however many times
  it is done, so the platform's default retries are fine.

- ticket_note and slack_post: neither recognises repeats (the ticket system
  says so outright; Slack is given no key here), so a resend would add a
  second note or message. They are sent with attempts=1; if the outcome is
  unknown a person is asked to check and add it if missing, rather than
  risking duplicates by retrying blindly.

Limit that can't be expressed with what is given: there is no way to ask
Stripe (or the ticket system, or Slack) "did this already happen?", so an
unknown outcome past the safe window can only be handed to a person.
"""

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"
REFUND_KEY = "refund-order-8812-400"

DAY = 24 * 60 * 60
# Retry the refund ourselves only while comfortably inside Stripe's 24-hour
# key memory, leaving room for the last attempt itself to take time.
SAFE_RETRY_WINDOW = 20 * 60 * 60
RETRY_PAUSE = 5 * 60


def _refund(ctx):
    """Refund once, safely. Returns True if done, False if unknown."""
    first_try = ctx.now()
    while True:
        try:
            result = ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY, attempts=1)
            if result is not None:
                return True
            # No answer yet: outcome unknown, treat like a failed attempt.
        except ctx.ActivityFailed:
            pass
        if ctx.now() - first_try >= SAFE_RETRY_WINDOW:
            return False
        ctx.sleep(RETRY_PAUSE)


def _once(ctx, name, *args):
    """Send a call that must not be repeated. Returns True if it answered."""
    try:
        return ctx.call(name, *args, attempts=1) is not None
    except ctx.ActivityFailed:
        return False


def workflow(ctx):
    if not _refund(ctx):
        ctx.report(
            f"Refund of {AMOUNT} for order {ORDER} has an unknown outcome and "
            f"can no longer be retried safely (Stripe key {REFUND_KEY!r} may "
            f"have expired). Check Stripe: if it was not refunded, refund it "
            f"by hand, then set the CRM status, note ticket {TICKET} and post "
            f"in {CHANNEL}. Nothing was recorded yet."
        )
        return

    # Idempotent: safe to let the platform retry as often as it needs.
    ctx.call("crm_status", ORDER, "refunded")

    note = f"Order {ORDER} was refunded {AMOUNT}."
    if not _once(ctx, "ticket_note", TICKET, note):
        ctx.report(
            f"Order {ORDER} was refunded, but adding the note to ticket "
            f"{TICKET} had an unknown outcome. Check the ticket and add "
            f"{note!r} only if it is missing."
        )

    message = f"Order {ORDER} has been refunded {AMOUNT}."
    if not _once(ctx, "slack_post", CHANNEL, message):
        ctx.report(
            f"Order {ORDER} was refunded, but posting in {CHANNEL} had an "
            f"unknown outcome. Check the channel and post {message!r} only "
            f"if it is missing."
        )
