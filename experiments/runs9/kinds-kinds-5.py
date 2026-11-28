"""Refund order 8812 by 400, then record the refund where support looks.

Kinds chosen per service:

- refund: "change" (moves money). Stripe remembers request keys for 24 hours, so the
  call carries an explicit key and remembers=24h. If a crash is followed by a long
  outage (up to two days), the key may be forgotten; the platform then won't resend
  and the call answers IN_DOUBT. In that case we must not tell support the order was
  refunded: we report it and stop, so a person checks Stripe.
- crm_status: "set" (writes a value; setting "refunded" twice is harmless).
- ticket_note: "irreversible" (no request ids: every call adds another note, so it
  must never be sent twice; in doubt, a person is told).
- slack_post: "irreversible" (the reference gives Slack no idempotency keys; a repeat
  would post a second message).

Note: nothing given lets the workflow look up whether a refund already happened, so an
in-doubt refund can't be settled by the workflow itself; it is left to a person.
"""

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

DAY = 24 * 60 * 60


def workflow(ctx):
    refund = ctx.call(
        "refund",
        ORDER,
        AMOUNT,
        kind="change",
        key="refund-order-%d" % ORDER,
        remembers=DAY,
    )
    if refund is ctx.IN_DOUBT:
        ctx.report(
            "Refund of %d for order %d may or may not have gone through at Stripe. "
            "Check Stripe; the CRM, ticket %d and %s were not updated."
            % (AMOUNT, ORDER, TICKET, CHANNEL)
        )
        return {"order": ORDER, "refunded": "in doubt"}
    if refund is None:
        # The service hasn't answered yet: record nothing until it has.
        return None

    ctx.call(
        "crm_status",
        ORDER,
        "refunded",
        kind="set",
        key="crm-status-%d-refunded" % ORDER,
    )

    message = "Order %d was refunded %d." % (ORDER, AMOUNT)

    note = ctx.call("ticket_note", TICKET, message, kind="irreversible")
    if note is ctx.IN_DOUBT:
        ctx.report(
            "Unsure whether the refund note was added to ticket %d; check it "
            "and add it by hand if missing (don't add a second one)." % TICKET
        )

    post = ctx.call("slack_post", CHANNEL, message, kind="irreversible")
    if post is ctx.IN_DOUBT:
        ctx.report(
            "Unsure whether the refund message was posted in %s; check the "
            "channel and post it by hand if missing." % CHANNEL
        )

    return {"order": ORDER, "refunded": AMOUNT}
