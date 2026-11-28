"""Refund order 8812 by 400, then record the refund where support looks.

Kinds chosen for each service:

- refund: "change" (it moves money). Stripe takes request keys and remembers
  them for 24 hours, so it gets a fixed key and remembers=24h. After an outage
  longer than that (the reference allows two days), the platform won't resend
  it, and the call answers ctx.IN_DOUBT instead of refunding twice.
- crm_status: "set" (it writes a value; a repeat writes the same value).
- ticket_note: "irreversible" (the ticket system has no request ids, so a
  repeat would add a second note; it must never be sent twice).
- slack_post: "irreversible" (no key is offered for it here, so a repeat
  would post twice).

Limits of what's given: there is no service to look up whether a refund
already happened, so a refund in doubt can't be settled by the workflow
itself; a person is told and nothing is recorded as refunded.
"""

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

DAY = 24 * 60 * 60


def _pending(ctx, answer, what):
    """True when a call gave no usable answer: not answered yet, or in doubt."""
    if answer is ctx.IN_DOUBT:
        # The platform has already told a person; say what it blocks.
        ctx.report(
            f"{what} for order {ORDER} may or may not have happened; "
            "the workflow stopped there. Check it and finish by hand."
        )
        return True
    if answer is None:
        # The service hasn't answered yet; the next run picks up from here.
        return True
    return False


def workflow(ctx):
    # A fixed key, not one from the call's place in the run, so the refund is
    # the same request to Stripe whatever path led here.
    refund = ctx.call(
        "refund",
        ORDER,
        AMOUNT,
        kind="change",
        key=f"refund-{ORDER}-{AMOUNT}",
        remembers=DAY,
    )
    if _pending(ctx, refund, "The refund"):
        # Never record a refund that may not have happened.
        return None

    status = ctx.call(
        "crm_status",
        ORDER,
        "refunded",
        kind="set",
        key=f"crm-status-{ORDER}-refunded",
    )
    if _pending(ctx, status, "Setting the CRM status to refunded"):
        return None

    note = ctx.call(
        "ticket_note",
        TICKET,
        f"Order {ORDER} was refunded {AMOUNT}.",
        kind="irreversible",
    )
    if _pending(ctx, note, f"Adding the refund note to ticket {TICKET}"):
        return None

    post = ctx.call(
        "slack_post",
        CHANNEL,
        f"Order {ORDER} was refunded {AMOUNT}.",
        kind="irreversible",
    )
    if _pending(ctx, post, f"Posting the refund in {CHANNEL}"):
        return None

    return {"order": ORDER, "refunded": AMOUNT, "refund": refund}
