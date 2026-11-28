"""Refund the orders in return batch 12, emailing each customer once their
refund is on its way.

- Orders over 500 need a manager's approval; a decline, or no answer within
  3 days of asking, skips the order.
- Each order is checked for fraud right before its refund, and skipped if it
  looks fraudulent. A fraud check more than an hour old is never used: if
  time has passed (a slow step, or a crash followed by an outage), the check
  is made again.
"""

BATCH = 12
APPROVAL_LIMIT = 500
APPROVAL_WINDOW = 3 * 24 * 3600   # how long the manager has to answer
FRAUD_CHECK_MAX_AGE = 3600        # a fraud check older than this is stale
POLL_EVERY = 10 * 60              # how often to look for a manager's answer
STRIPE_REMEMBERS = 24 * 3600      # Stripe remembers request keys for 24 hours


def fetch_returns(ctx):
    # A read may not have answered yet; wait until it has.
    while True:
        orders = ctx.call("returns", BATCH, kind="read")
        if orders is not None:
            return orders
        ctx.sleep(POLL_EVERY)


def approved(ctx, order):
    """Ask a manager about the order; True only on an approval within the
    window. A decline or silence for 3 days means no."""
    asked_at = ctx.now()
    # Putting a request in the queue creates something, so it is a change;
    # the key ties it to this batch and order so a retry adds no second
    # request.
    asked = ctx.call("ask_manager", order, kind="change",
                     key="batch-%d-ask-%s" % (BATCH, order))
    if asked is ctx.IN_DOUBT:
        # The platform has told a person; we may still get a decision, so we
        # keep waiting for one as if the request went through.
        pass
    while True:
        answer = ctx.call("decision", order, kind="read")
        if answer is True:
            return True
        if answer is False:
            return False
        # No answer yet. The deadline is measured from when we asked, using
        # the journalled clock, so a replay takes the same path.
        if ctx.now() - asked_at >= APPROVAL_WINDOW:
            return False
        ctx.sleep(POLL_EVERY)


def fresh_fraud_verdict(ctx, order):
    """Check the order for fraud and return (looks_fraudulent, checked_at)."""
    while True:
        verdict = ctx.call("fraud_check", order, kind="read")
        if verdict is not None:
            return verdict, ctx.now()
        ctx.sleep(60)


def refund_order(ctx, order, amount):
    looks_fraudulent, checked_at = fresh_fraud_verdict(ctx, order)
    while True:
        if looks_fraudulent:
            return "fraud"
        # Read the clock immediately before refunding: after a crash and an
        # outage the check above may be days old on resume, and we must not
        # refund on it.
        if ctx.now() - checked_at <= FRAUD_CHECK_MAX_AGE:
            break
        looks_fraudulent, checked_at = fresh_fraud_verdict(ctx, order)

    # NOTE (limit of the platform): a crash after the clock reading above is
    # journalled but before the refund is sent, followed by a long outage,
    # would still send the refund on a check older than an hour. Nothing in
    # ctx lets a call be made conditional on the time it is actually sent,
    # so this window can be narrowed but not closed.

    # A refund moves money, so it is a change with a key Stripe recognises.
    # Stripe forgets keys after 24 hours; past that a retry could refund
    # twice, so the platform puts the call in doubt instead of resending.
    result = ctx.call("refund", order, amount, kind="change",
                      key="batch-%d-refund-%s" % (BATCH, order),
                      remembers=STRIPE_REMEMBERS)
    if result is ctx.IN_DOUBT:
        return "in_doubt"
    return "refunded"


def workflow(ctx):
    orders = fetch_returns(ctx)
    for record in orders:
        order = record["order"]
        amount = record["amount"]

        if amount > APPROVAL_LIMIT and not approved(ctx, order):
            continue

        outcome = refund_order(ctx, order, amount)
        if outcome == "fraud":
            continue
        if outcome == "in_doubt":
            # We don't know whether the money went out, so we don't tell the
            # customer it is on its way. The platform has already told a
            # person; this says what is held back.
            ctx.report("Refund for order %s (amount %s) in batch %d is in "
                       "doubt; the customer was not emailed. Check Stripe, "
                       "and email them if it went through."
                       % (order, amount, BATCH))
            continue

        # An email can't be recognised as a repeat: irreversible, so it is
        # sent at most once, and a person is told if it is in doubt.
        ctx.call("email", order,
                 "Your refund of %s for order %s is on its way." % (amount, order),
                 kind="irreversible")
