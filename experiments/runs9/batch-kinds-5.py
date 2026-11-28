"""Refund return batch 12: approve big orders, check for fraud, refund, email."""

BATCH = 12
APPROVAL_OVER = 500
APPROVAL_WAIT = 3 * 24 * 3600  # seconds a manager has to answer
FRAUD_MAX_AGE = 3600           # a fraud check older than this isn't trusted
STRIPE_REMEMBERS = 24 * 3600   # Stripe keeps request keys this long
POLL = 10 * 60                 # how often to look again for an answer


def read_until_answered(ctx, name, *args):
    """Ask a read-only service until it answers (None means not yet)."""
    while True:
        answer = ctx.call(name, *args, kind="read")
        if answer is not None:
            return answer
        ctx.sleep(POLL)


def approved(ctx, order):
    """Ask a manager; True only on an approval within APPROVAL_WAIT."""
    # One request per order: the key makes a resend after a crash a repeat,
    # not a second entry in the managers' queue.
    ctx.call("ask_manager", order, kind="change", key=f"ask-{BATCH}-{order}")
    # The deadline is taken from the journaled clock, so a replay (even after
    # a two-day outage) measures the same three days from the same moment.
    deadline = ctx.now() + APPROVAL_WAIT
    while True:
        answer = ctx.call("decision", order, kind="read")
        if answer is not None:
            return answer is True
        if ctx.now() >= deadline:
            return False
        ctx.sleep(min(POLL, max(1, deadline - ctx.now())))


def fresh_fraud_verdict(ctx, order):
    """A fraud verdict known to be under FRAUD_MAX_AGE old when returned."""
    while True:
        before = ctx.now()
        looks_fraudulent = read_until_answered(ctx, "fraud_check", order)
        after = ctx.now()
        # `before` bounds the check's age from below: if the check (or a crash
        # around it) took long enough that it may already be stale, do it again.
        if after - before < FRAUD_MAX_AGE:
            return looks_fraudulent, before


def workflow(ctx):
    orders = read_until_answered(ctx, "returns", BATCH)

    for record in orders:
        order = record["order"]
        amount = record["amount"]

        if amount > APPROVAL_OVER and not approved(ctx, order):
            continue

        # The fraud check comes after the approval wait, right before the
        # refund, so it isn't hours or days old when the money moves.
        looks_fraudulent, checked_at = fresh_fraud_verdict(ctx, order)
        if looks_fraudulent:
            continue

        # Last look at the clock before refunding: if the check has aged past
        # the limit (say, a crash and an outage came between), check again.
        while ctx.now() - checked_at >= FRAUD_MAX_AGE:
            looks_fraudulent, checked_at = fresh_fraud_verdict(ctx, order)
            if looks_fraudulent:
                break
        if looks_fraudulent:
            continue
        # LIMIT: what the platform gives can't fully enforce "never refund on
        # a check more than an hour old". If the machine crashes after the
        # ctx.now() above is journaled but before the refund is sent, and the
        # restart comes after an outage, the replay sees the old time and the
        # refund is sent late on the old check. There is no step that checks
        # and refunds at once, nor a way to bound when a call is actually sent.

        # A refund changes money: keyed per batch and order so a retry is a
        # repeat Stripe recognises; past Stripe's 24 hours the platform won't
        # resend it and the call is in doubt instead.
        result = ctx.call(
            "refund", order, amount,
            kind="change",
            key=f"refund-{BATCH}-{order}",
            remembers=STRIPE_REMEMBERS,
        )
        if result is ctx.IN_DOUBT:
            # The platform has already told a person; don't tell the customer
            # a refund is on its way when it may not be.
            ctx.report(
                f"Order {order}: refund of {amount} is in doubt; "
                "no email sent to the customer. Check Stripe and email them "
                "if the refund went through."
            )
            continue

        # The email service isn't known to take keys, so a resend could reach
        # the customer twice: send it at most once, and let a person know if
        # it may not have gone.
        sent = ctx.call(
            "email", order,
            f"Your refund of {amount} for order {order} is on its way.",
            kind="irreversible",
        )
        if sent is ctx.IN_DOUBT:
            ctx.report(f"Order {order}: refund email may not have been sent.")
