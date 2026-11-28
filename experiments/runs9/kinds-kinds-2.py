"""Refund order 8812 by 400, then record the refund where support looks.

Kinds chosen per call:
- refund: "change" (it moves money). Stripe remembers request keys for 24 hours, so the call
  carries an explicit key tied to this order and refund, and remembers=24h. After an outage longer
  than that (the platform allows two days), a retry could refund twice; the platform then answers
  IN_DOUBT instead of resending, and we stop and tell a person rather than record a refund that
  may not have happened.
- crm_status: "set" (it writes a value; setting "refunded" twice is harmless). Keyed.
- ticket_note: "irreversible": the ticket system has no request ids, so every call adds another
  note; a repeat can't be recognised, so it must never be sent twice.
- slack_post: "irreversible": nothing in the task says Slack takes request keys, so a resent post
  would show twice. In doubt, a person is told.

Not expressible with what is given: there is no way to ask the ticket system or Slack whether the
note or message already exists, so an in-doubt note or post can only be handed to a person, not
checked and finished by the workflow.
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
        key="refund-order-8812-400",
        remembers=DAY,
    )
    if refund is ctx.IN_DOUBT:
        # The refund may or may not have gone through; the platform has already told a person.
        # Recording "refunded" everywhere could be false, so stop here.
        ctx.report(
            "Refund of 400 for order 8812 is in doubt: check Stripe before recording it in the "
            "CRM, ticket 55 and #refunds. Nothing was recorded."
        )
        return
    if refund is None:
        # The payment provider hasn't answered yet: nothing is recorded until it has.
        return

    status = ctx.call(
        "crm_status",
        ORDER,
        "refunded",
        kind="set",
        key="crm-status-order-8812-refunded",
    )
    if status is ctx.IN_DOUBT:
        ctx.report("Order 8812 was refunded, but setting its CRM status to 'refunded' is in doubt.")

    note = ctx.call(
        "ticket_note",
        TICKET,
        "Order 8812 was refunded 400.",
        kind="irreversible",
    )
    if note is ctx.IN_DOUBT:
        ctx.report(
            "Order 8812 was refunded, but the note on ticket 55 may not have been added: check "
            "the ticket before adding it by hand, so it isn't there twice."
        )

    post = ctx.call(
        "slack_post",
        CHANNEL,
        "Order 8812 was refunded 400.",
        kind="irreversible",
    )
    if post is ctx.IN_DOUBT:
        ctx.report(
            "Order 8812 was refunded, but the message in #refunds may not have been posted: check "
            "the channel before posting it by hand."
        )
