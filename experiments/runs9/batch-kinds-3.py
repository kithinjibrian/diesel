"""Refund return batch 12: approve big orders, fraud-check, refund, email.

State lives in ordinary variables: the platform replays the journal after a
crash, so every decision below is re-taken from recorded answers.
"""

BATCH = 12
APPROVAL_LIMIT = 500          # orders over this need a manager's approval
APPROVAL_WAIT = 3 * 24 * 3600  # no answer within 3 days: skip the order
FRAUD_MAX_AGE = 3600          # never refund on a fraud check older than this
STRIPE_REMEMBERS = 24 * 3600  # Stripe keeps request keys for 24 hours
POLL = 10 * 60                # how often to look for the manager's decision


def approved(ctx, order):
    """Ask a manager about the order; True only on an approval within 3 days."""
    # Keyed by order, so a retry after a lost reply doesn't queue a second
    # request. (How long the queue remembers keys isn't given.)
    asked = ctx.call("ask_manager", order, kind="change",
                     key="batch%d-ask-%d" % (BATCH, order))
    if asked is ctx.IN_DOUBT:
        # We can't tell whether the request reached the queue; we still look
        # for a decision, which answers either way.
        pass
    asked_at = ctx.now()
    while True:
        answer = ctx.call("decision", order, kind="read")
        if answer is True:
            return True
        if answer is False:
            return False
        if ctx.now() - asked_at >= APPROVAL_WAIT:
            # Limit: after an outage we look once more past the deadline, and
            # an answer found then is taken even if the manager gave it late;
            # the service doesn't say when the decision was made.
            return False
        ctx.sleep(POLL)


def fresh_fraud_verdict(ctx, order):
    """A fraud verdict and the time it was taken."""
    checked_at = ctx.now()
    fraudulent = ctx.call("fraud_check", order, kind="read")
    return fraudulent, checked_at


def workflow(ctx):
    orders = ctx.call("returns", BATCH, kind="read")
    if not orders:
        return

    seen = set()
    for record in orders:
        order = record["order"]
        amount = record["amount"]
        # A batch listing an order twice must not refund it twice.
        if order in seen:
            continue
        seen.add(order)

        if amount > APPROVAL_LIMIT and not approved(ctx, order):
            continue

        # The fraud check is taken after approval (which can take days), and
        # re-taken whenever it has gone stale before the refund is sent.
        fraudulent, checked_at = fresh_fraud_verdict(ctx, order)
        while ctx.now() - checked_at > FRAUD_MAX_AGE:
            fraudulent, checked_at = fresh_fraud_verdict(ctx, order)
        if fraudulent is not False:
            # True, or no clear answer: don't refund on anything but a clean
            # check.
            if fraudulent is not True:
                ctx.report("Order %d: fraud check gave no answer; not refunded"
                           % order)
            continue

        # Limit that can't be expressed here: the age test above reads
        # ctx.now(), and the refund is sent just after. If the machine crashes
        # between that clock reading and the refund being sent, and stays down
        # (an outage can last two days), the replay sees the recorded, fresh
        # time and sends the refund on a check that is now old. The platform
        # gives no way to make a send conditional on the real time of sending.
        refunded = ctx.call("refund", order, amount, kind="change",
                            key="batch%d-refund-%d" % (BATCH, order),
                            remembers=STRIPE_REMEMBERS)
        if refunded is ctx.IN_DOUBT:
            # Past Stripe's 24 hours a retry could pay twice, so the platform
            # doesn't send it; a person must find out whether it went through.
            ctx.report("Order %d: refund of %s may or may not have been made; "
                       "check Stripe, and email the customer if it was"
                       % (order, amount))
            continue

        # An email can't be recognised as a repeat, so it is never sent twice;
        # if it's in doubt the platform tells a person.
        ctx.call("email", order,
                 "Your refund of %s for order %d is on its way." % (amount, order),
                 kind="irreversible")
