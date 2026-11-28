"""Refund order 8812 by 400, then record the refund where support looks.

Kinds chosen per service:
- refund: "change" (it moves money). Stripe takes request keys and remembers
  them 24 hours, so it gets an explicit key and remembers=86400. If a retry
  would fall past those 24 hours (e.g. a two-day outage after a crash), the
  platform won't resend; the call is in doubt and a person is told.
- crm_status: "set" (writes a value; repeating it is harmless).
- ticket_note: "irreversible" (no request ids: every call adds a note, so it
  must never be sent twice; in doubt, a person is told).
- slack_post: "irreversible" (nothing says Slack recognises a repeat post, so
  a resend could post twice; in doubt, a person is told).
"""

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

REFUND_KEY = "refund-order-8812-400"
STRIPE_REMEMBERS = 24 * 60 * 60

# How long to keep asking for a refund answer that hasn't come yet. Repeats
# carry the same key, so they are only safe while Stripe still remembers it;
# stop well inside the 24 hours.
POLL_EVERY = 60
POLL_FOR = 12 * 60 * 60


def _refund(ctx):
    """Ask for the refund, re-asking with the same key while no answer has come.

    Returns the answer, ctx.IN_DOUBT, or None if no answer came in time.
    """
    started = ctx.now()
    while True:
        answer = ctx.call(
            "refund", ORDER, AMOUNT,
            kind="change", key=REFUND_KEY, remembers=STRIPE_REMEMBERS,
        )
        if answer is not None:
            return answer
        if ctx.now() - started >= POLL_FOR:
            return None
        ctx.sleep(POLL_EVERY)


def _until_answered(ctx, name, *args, kind):
    """Call a set (safe to repeat with its key) until it answers."""
    key = f"{name}-{ORDER}-" + "-".join(str(a) for a in args)
    while True:
        answer = ctx.call(name, *args, kind=kind, key=key)
        if answer is not None:
            return answer
        ctx.sleep(POLL_EVERY)


def workflow(ctx):
    result = _refund(ctx)

    if result is ctx.IN_DOUBT:
        # The platform has already told a person; don't record a refund that
        # may not have happened, and don't risk refunding twice.
        ctx.report(
            f"Refund of {AMOUNT} for order {ORDER} is in doubt: check Stripe "
            f"(key {REFUND_KEY}). CRM, ticket {TICKET} and {CHANNEL} were NOT "
            "updated."
        )
        return {"refunded": "in doubt"}

    if result is None:
        ctx.report(
            f"Refund of {AMOUNT} for order {ORDER} got no answer from Stripe "
            f"within {POLL_FOR // 3600} hours (key {REFUND_KEY}); stopped "
            "re-asking before Stripe forgets the key. Check Stripe. CRM, "
            f"ticket {TICKET} and {CHANNEL} were NOT updated."
        )
        return {"refunded": "unknown"}

    if isinstance(result, dict) and result.get("error"):
        ctx.report(f"Refund for order {ORDER} failed: {result}")
        return {"refunded": False, "refund": result}

    # A set: safe to repeat, so wait for its answer.
    crm = _until_answered(ctx, "crm_status", ORDER, "refunded", kind="set")

    # Irreversible: sent once. A None here means no answer yet, and asking
    # again would add a second note / post a second message, so it is not
    # re-asked. (With only `ctx.call`, there's no way to ask "did my earlier
    # call land?" for these services.)
    note = ctx.call(
        "ticket_note", TICKET, f"Order {ORDER} was refunded {AMOUNT}.",
        kind="irreversible",
    )
    post = ctx.call(
        "slack_post", CHANNEL, f"Order {ORDER} was refunded {AMOUNT}.",
        kind="irreversible",
    )

    for what, answer in (("ticket note", note), ("Slack post", post)):
        if answer is ctx.IN_DOUBT:
            ctx.report(
                f"The {what} about the refund of order {ORDER} is in doubt: "
                "check it was made, and make it by hand if not."
            )
        elif answer is None:
            ctx.report(
                f"The {what} about the refund of order {ORDER} has no answer "
                "yet: check it was made, and make it by hand if not."
            )

    return {
        "refunded": True,
        "refund": result,
        "crm": crm,
        "ticket_note": note,
        "slack_post": post,
    }
