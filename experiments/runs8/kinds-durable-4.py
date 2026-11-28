"""Refund order 8812 by 400, then record the refund where support looks.

Each service is treated according to what a repeat of it does:

- refund: Stripe deduplicates by key, but only for 24 hours, and an outage
  can keep the workflow down for two days. If the platform re-sent the
  refund automatically after such an outage, Stripe would no longer know
  the key and would refund a second time. So every send is made with
  attempts=1, and the workflow itself decides whether to send again: only
  while the first send is under 23 hours old (a margin under Stripe's 24).
  Past that, it is unknown whether the money went out, and a person is told
  to check rather than risking a double refund.
- crm_status: setting a field to the same value twice is harmless, so the
  platform is left to retry it as often as it takes.
- ticket_note and slack_post: no request ids, so a re-send adds a second
  note / message. Each is sent with attempts=1; if it gives no result, it
  may or may not have happened, and a person is told to check instead of
  sending it again blindly.

Limit: there is no service to ask Stripe (or the ticket system, or Slack)
whether an earlier request went through, so where the outcome is unknown the
best this workflow can do is report it to a person.
"""

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"
REFUND_KEY = "refund-order-8812"

# Stripe remembers keys for 24 hours; stop re-sending an hour before that.
KEY_WINDOW = 23 * 60 * 60
RETRY_PAUSE = 60


def do_refund(ctx):
    """Refund once. Returns Stripe's answer, or None if the outcome is unknown."""
    first_sent = ctx.now()
    while True:
        try:
            return ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY, attempts=1)
        except ctx.ActivityFailed:
            pass
        # The send may or may not have reached Stripe. A re-send with the same
        # key is safe only while Stripe still remembers the key.
        if ctx.now() - first_sent >= KEY_WINDOW:
            ctx.report(
                "Refund of %d for order %d: unknown whether it went through "
                "(no answer from Stripe, and its request key has expired, so it "
                "was not sent again). Check Stripe; if it was refunded, set the "
                "CRM status, add a note to ticket %d and post in %s by hand."
                % (AMOUNT, ORDER, TICKET, CHANNEL)
            )
            return None
        ctx.sleep(RETRY_PAUSE)


def send_once(ctx, name, args, what):
    """Send a call that duplicates on repeat; report if its outcome is unknown."""
    try:
        return ctx.call(name, *args, attempts=1)
    except ctx.ActivityFailed:
        ctx.report(
            "Order %d was refunded, but it is unknown whether %s happened "
            "(not re-sent, to avoid a duplicate). Please check and add it by "
            "hand if it is missing." % (ORDER, what)
        )
        return None


def workflow(ctx):
    refund = do_refund(ctx)
    if refund is None:
        # Not refunded, or not known to be: record nothing as refunded.
        return

    # Idempotent: let the platform retry until it is recorded.
    ctx.call("crm_status", ORDER, "refunded")

    send_once(
        ctx,
        "ticket_note",
        (TICKET, "Order %d was refunded (%d)." % (ORDER, AMOUNT)),
        "the note on ticket %d" % TICKET,
    )
    send_once(
        ctx,
        "slack_post",
        (CHANNEL, "Order %d was refunded (%d)." % (ORDER, AMOUNT)),
        "the message in %s" % CHANNEL,
    )
