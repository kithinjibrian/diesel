"""A refund of 400 on order 8812 for customer 77, which a manager must approve
and the customer may withdraw at any time before it is made.

Every step is recorded in ctx.store so that a restart from the top, at any
line, finds what was already done and carries on.
"""

ORDER = 8812
CUSTOMER = 77
AMOUNT = 400

WAIT_LIMIT = 3 * 86_400        # how long to wait for the manager
STRIPE_KEY_LIFE = 24 * 3_600   # Stripe remembers a request key this long
POLL = 600                     # seconds between looks at the decision
REFUND_KEY = f"refund-{ORDER}"


def finish(ctx, outcome):
    ctx.store.put("outcome", outcome)


def is_withdrawn(ctx):
    """Whether the customer has withdrawn, asked now. A lookup changes
    nothing, so an unknown reply is simply asked again."""
    while True:
        try:
            return bool(ctx.call("withdrawn", ORDER))
        except ctx.Unknown:
            ctx.sleep(30)


def ask_manager_once(ctx):
    """ask_manager takes no key: the queue can't tell a repeat from a new
    request, so it is sent at most once. If we can't tell whether it went,
    a person is told, and we still wait for a decision (it may have gone)."""
    state = ctx.store.get("ask_state")
    if state is None:
        ctx.store.put("ask_state", "sending")
        try:
            ctx.call("ask_manager", ORDER)
            ctx.store.put("ask_state", "sent")
        except ctx.Unknown:
            ctx.store.put("ask_state", "unknown")
            ctx.report(f"the approval request for order {ORDER} may not have "
                       f"reached the managers' queue; please check")
    elif state == "sending":
        # Crashed between saving "sending" and saving "sent": it may have gone.
        ctx.store.put("ask_state", "unknown")
        ctx.report(f"the approval request for order {ORDER} may not have "
                   f"reached the managers' queue; please check")
    # The clock for the 3-day wait starts once, and survives restarts.
    if ctx.store.get("asked_at") is None:
        ctx.store.put("asked_at", ctx.now())


def wait_for_decision(ctx):
    """True (approved), False (declined), "withdrawn", or "timeout"."""
    saved = ctx.store.get("decision")
    if saved is not None:
        return saved
    asked_at = ctx.store.get("asked_at")
    while True:
        # Withdrawal ends the wait early: no point waiting for a manager.
        if is_withdrawn(ctx):
            return "withdrawn"
        try:
            answer = ctx.call("decision", ORDER)   # None until decided
        except ctx.Unknown:
            answer = None                          # a lookup: just ask again
        if answer is not None:
            ctx.store.put("decision", bool(answer))
            return bool(answer)
        if ctx.now() - asked_at > WAIT_LIMIT:
            return "timeout"
        ctx.sleep(POLL)


def refund(ctx):
    """Refund through Stripe with one key for this order, on every attempt.

    Before every attempt, withdrawal is checked again, fresh: the request
    must still stand when the refund is made. (There remains a gap of one
    call between that check and Stripe acting; a withdrawal landing in that
    gap can't be caught with these services, which offer no way to make the
    check and the refund one step.)
    """
    started = ctx.store.get("refund_started_at")
    if started is None:
        if is_withdrawn(ctx):
            finish(ctx, "withdrawn")
            return
        started = ctx.now()
        ctx.store.put("refund_started_at", started)
    else:
        # An earlier attempt may or may not have reached Stripe.
        if ctx.now() - started > STRIPE_KEY_LIFE:
            # Stripe no longer remembers the key: a retry could refund twice.
            ctx.report(f"refund of {AMOUNT} on order {ORDER} for customer "
                       f"{CUSTOMER} may or may not have been made, and the "
                       f"Stripe key has expired; please check Stripe")
            finish(ctx, "refund_unknown")
            return
        if is_withdrawn(ctx):
            # Withdrawn now, but an earlier attempt may already have refunded.
            ctx.report(f"customer {CUSTOMER} withdrew the refund on order "
                       f"{ORDER}, but an earlier refund attempt may have gone "
                       f"through; please check Stripe")
            finish(ctx, "withdrawn_refund_unknown")
            return

    while True:
        try:
            ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY)
            ctx.store.put("refunded", True)
            finish(ctx, "refunded")
            return
        except ctx.Unknown:
            # Same key: Stripe does it at most once, while it remembers it.
            if ctx.now() - started > STRIPE_KEY_LIFE:
                ctx.report(f"refund of {AMOUNT} on order {ORDER} may or may "
                           f"not have been made, and the Stripe key has "
                           f"expired; please check Stripe")
                finish(ctx, "refund_unknown")
                return
            ctx.sleep(60)
            if is_withdrawn(ctx):
                ctx.report(f"customer {CUSTOMER} withdrew the refund on order "
                           f"{ORDER} after an attempt whose reply never came; "
                           f"please check Stripe")
                finish(ctx, "withdrawn_refund_unknown")
                return


def main(ctx):
    if ctx.store.get("outcome") is not None:
        return                                    # already finished

    # A refund already under way is finished first, whatever else happened.
    if ctx.store.get("refund_started_at") is not None:
        refund(ctx)
        return

    # Withdrawn before we even asked: nothing to do.
    if ctx.store.get("ask_state") is None and is_withdrawn(ctx):
        finish(ctx, "withdrawn")
        return

    ask_manager_once(ctx)

    result = wait_for_decision(ctx)
    if result == "withdrawn":
        finish(ctx, "withdrawn")
    elif result == "timeout":
        ctx.report(f"no manager decision on the refund for order {ORDER} "
                   f"within 3 days; not refunded")
        finish(ctx, "timeout")
    elif result is False:
        finish(ctx, "declined")
    else:
        refund(ctx)
