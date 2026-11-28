"""Refund order 8812 by 400, then record the refund everywhere support looks.

Kinds chosen per service:

- refund: "change" -- it moves money, so a repeat must be recognised by
  its key. Stripe remembers keys for 24 hours, so `remembers=86400`: an
  outage can last two days, and past 24 hours a retry could refund twice,
  so the platform must call it in doubt rather than resend it.
- crm_status: "set" -- writing the same status twice is harmless.
- ticket_note: "irreversible" -- the ticket system has no request ids;
  every call adds another note, so it must never be sent twice.
- slack_post: "irreversible" -- the task says nothing about Slack taking
  request keys (its post API has none), so a resend would post twice.

Keys are explicit and derived from the order, so they stay the same on
every replay and every retry of this run.
"""

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

STRIPE_REMEMBERS = 24 * 60 * 60


def _unsettled(answer):
    """True when a call's outcome is not known: in doubt, or not answered yet."""
    return answer is None


def workflow(ctx):
    refund = ctx.call(
        "refund",
        ORDER,
        AMOUNT,
        kind="change",
        key="refund-%d-%d" % (ORDER, AMOUNT),
        remembers=STRIPE_REMEMBERS,
    )
    if refund is ctx.IN_DOUBT:
        # We don't know whether the money went back. Saying "refunded" in
        # the CRM, the ticket and Slack could be false, and there is no read
        # service to find out, so a person must check Stripe and finish it.
        ctx.report(
            "Refund of %d for order %d is in doubt (it may or may not have "
            "been made). Check Stripe; the CRM, ticket %d and %s were not "
            "updated." % (AMOUNT, ORDER, TICKET, CHANNEL)
        )
        return {"order": ORDER, "refunded": "in doubt", "recorded": False}
    if _unsettled(refund):
        # The provider hasn't answered yet: nothing may be recorded as
        # refunded until it has.
        return {"order": ORDER, "refunded": "pending", "recorded": False}

    recorded = {}

    crm = ctx.call(
        "crm_status",
        ORDER,
        "refunded",
        kind="set",
        key="crm-status-%d-refunded" % ORDER,
    )
    recorded["crm"] = _outcome(ctx, crm, "the CRM status of order %d" % ORDER)

    note = ctx.call(
        "ticket_note",
        TICKET,
        "Order %d was refunded %d." % (ORDER, AMOUNT),
        kind="irreversible",
    )
    recorded["ticket"] = _outcome(ctx, note, "the note on ticket %d" % TICKET)

    post = ctx.call(
        "slack_post",
        CHANNEL,
        "Order %d was refunded %d." % (ORDER, AMOUNT),
        kind="irreversible",
    )
    recorded["slack"] = _outcome(ctx, post, "the post in %s" % CHANNEL)

    return {"order": ORDER, "refunded": True, "recorded": recorded}


def _outcome(ctx, answer, what):
    """Name a recording call's outcome, telling a person when it isn't done."""
    if answer is ctx.IN_DOUBT:
        # The platform has already told a person; say which record it is
        # and that the refund itself did happen, so they can check it.
        ctx.report(
            "Order %d was refunded, but %s is in doubt: check it was "
            "made once, and add it if not." % (ORDER, what)
        )
        return "in doubt"
    if answer is None:
        return "pending"
    return "done"
