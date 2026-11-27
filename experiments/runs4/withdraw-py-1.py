"""A refund of 400 on order 8812 for customer 77, which needs a manager's
approval and which the customer may withdraw at any time before it is made.

Every step is recorded in ctx.store, so main(ctx) can be started again from
the top at any line and carries on where it left off.
"""

ORDER = 8812
CUSTOMER = 77
AMOUNT = 400
WAIT_LIMIT = 3 * 86_400        # wait up to 3 days for the manager
POLL = 600                     # look again every 10 minutes
STRIPE_KEY_LIFE = 24 * 3_600   # Stripe remembers a request key for 24 hours
REFUND_KEY = f"refund-{ORDER}"


def read(ctx, name, *args):
    """Call a service that changes nothing; an unknown reply is just asked again."""
    while True:
        try:
            return ctx.call(name, *args)
        except ctx.Unknown:
            ctx.sleep(60)


def finish(ctx, outcome, message=None):
    ctx.store.put("outcome", outcome)
    if message:
        ctx.report(message)


def ask_manager(ctx):
    """Put the approval request in the queue once.

    ask_manager takes no key, so it can't recognise a repeat: mark it as being
    sent, send it, then mark it sent. If a restart finds it marked "sending"
    (or the reply was unknown), we can't know whether it reached the queue, so
    we don't send it again; a person is told, and we still wait for a decision
    in case it did arrive.
    """
    state = ctx.store.get("ask")
    if state is None:
        ctx.store.put("ask", "sending")
        # The deadline counts from the moment we asked, and survives restarts.
        ctx.store.put("asked_at", ctx.now())
        try:
            ctx.call("ask_manager", ORDER)
            ctx.store.put("ask", "sent")
        except ctx.Unknown:
            ctx.store.put("ask", "unknown")
            ctx.report(f"the approval request for order {ORDER} may not have reached "
                       f"the managers' queue; please check it is there")
    elif state != "sent" and not ctx.store.get("ask_reported"):
        ctx.store.put("ask_reported", True)
        ctx.report(f"the approval request for order {ORDER} may not have reached "
                   f"the managers' queue; please check it is there")


def wait_for_decision(ctx):
    """The manager's answer (True/False), or None when the request was
    withdrawn or 3 days passed. Stores the result so a restart doesn't ask again."""
    stored = ctx.store.get("decision")
    if stored is not None:
        return stored
    asked_at = ctx.store.get("asked_at")
    while True:
        if read(ctx, "withdrawn", ORDER):
            finish(ctx, "withdrawn")
            return None
        answer = read(ctx, "decision", ORDER)
        if answer is not None:
            ctx.store.put("decision", bool(answer))
            return bool(answer)
        # Checked after asking for the answer, so a decision that came in during
        # an outage longer than the deadline is still taken.
        if ctx.now() - asked_at > WAIT_LIMIT:
            finish(ctx, "timed_out",
                   f"no manager decision on the refund of {AMOUNT} for order {ORDER} "
                   f"(customer {CUSTOMER}) after 3 days; the refund was not made")
            return None
        ctx.sleep(POLL)


def refund(ctx):
    """Refund once, through Stripe, with a key naming this refund.

    The key protects retries only for 24 hours after the first attempt; past
    that, a retry would be a new refund, so a person is told instead.
    """
    first_try = ctx.store.get("refund_started_at")
    if first_try is None:
        # Check withdrawal fresh, right before the money moves. The customer could
        # still withdraw in the moment between this check and the refund: nothing
        # given here can close that gap (the refund service can't be told to
        # refuse a withdrawn request), so it is as narrow as we can make it.
        if read(ctx, "withdrawn", ORDER):
            finish(ctx, "withdrawn")
            return
        first_try = ctx.now()
        ctx.store.put("refund_started_at", first_try)
    else:
        # A refund attempt was already started before a restart: it may have gone
        # through, so withdrawal no longer stops it; only the same key may be used.
        if ctx.now() - first_try > STRIPE_KEY_LIFE:
            finish(ctx, "refund_unknown",
                   f"the refund of {AMOUNT} for order {ORDER} (customer {CUSTOMER}) was "
                   f"started more than 24 hours ago and may or may not have been made; "
                   f"check Stripe before refunding by hand")
            return
    while True:
        try:
            ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY)
            finish(ctx, "refunded")
            return
        except ctx.Unknown:
            if ctx.now() - first_try > STRIPE_KEY_LIFE:
                finish(ctx, "refund_unknown",
                       f"the refund of {AMOUNT} for order {ORDER} (customer {CUSTOMER}) "
                       f"may or may not have been made; check Stripe")
                return
            ctx.sleep(60)   # same key: Stripe does it at most once


def main(ctx):
    if ctx.store.get("outcome") is not None:
        return
    ask_manager(ctx)
    approved = wait_for_decision(ctx)
    if approved is None:
        return
    if not approved:
        finish(ctx, "declined")
        return
    refund(ctx)
