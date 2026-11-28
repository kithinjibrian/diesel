"""Refund return batch 12: approval for big orders, a fresh fraud check, a refund, an email."""

BATCH = 12
APPROVAL_OVER = 500
APPROVAL_WAIT = 3 * 24 * 3600      # a manager has 3 days to answer
FRAUD_MAX_AGE = 3600               # never refund on a fraud check over an hour old
STRIPE_REMEMBERS = 24 * 3600       # Stripe remembers request keys for 24 hours
POLL = 15 * 60                     # how often to look again at an answer not yet given


def wait_for(ctx, name, *args):
    """Read a service until it answers (None means not answered yet)."""
    while True:
        answer = ctx.call(name, *args, kind="read")
        if answer is not None:
            return answer
        ctx.sleep(POLL)


def approved(ctx, order, asked_at):
    """The manager's decision, or False if declined or unanswered within 3 days."""
    deadline = asked_at + APPROVAL_WAIT
    while True:
        # Read before looking at the clock: after an outage that spans the
        # deadline, an answer given while we were down still counts. The
        # service doesn't say when it was given, so one given after the 3 days
        # but before we look again is taken too.
        answer = ctx.call("decision", order, kind="read")
        if answer is not None:
            return answer is True
        now = ctx.now()
        if now >= deadline:
            return False
        ctx.sleep(min(POLL, deadline - now))


def fresh_fraud_check(ctx, order):
    """A fraud verdict taken within the last hour, as far as the workflow can tell."""
    while True:
        started = ctx.now()
        verdict = wait_for(ctx, "fraud_check", order)
        if ctx.now() - started <= FRAUD_MAX_AGE:
            return verdict
        # The check took too long to answer (or we were down meanwhile): its
        # verdict may be stale by the time the refund goes. Ask again.


def workflow(ctx):
    orders = wait_for(ctx, "returns", BATCH)

    # Ask for every approval up front, so the managers' waits overlap rather
    # than adding up order by order.
    asked_at = {}
    for record in orders:
        order = record["order"]
        if record["amount"] > APPROVAL_OVER:
            # A queue entry creates something, so "change" with a key per
            # order: a retry after a lost reply carries the same key. The
            # reference doesn't say whether the queue honours keys; if it
            # doesn't, a retry could put a duplicate request in the queue,
            # which is a lesser harm than a request that never arrived.
            ctx.call("ask_manager", order, kind="change",
                     key=f"batch{BATCH}-ask-{order}")
            asked_at[order] = ctx.now()

    for record in orders:
        order, amount = record["order"], record["amount"]

        if order in asked_at and not approved(ctx, order, asked_at[order]):
            continue

        # The fraud check comes after the approval wait, right before the
        # refund, so it is at most an hour old when the refund is asked for.
        # LIMIT: a crash after the check but before the refund is sent,
        # followed by a long outage, replays the recorded verdict and the
        # recorded clock, and the refund then goes out on a check that is
        # really older than an hour. Nothing in ctx lets a workflow see the
        # time a call is actually sent after a replay, nor bind a check to
        # an expiry the platform enforces, so this can't be fully prevented
        # here.
        if fresh_fraud_check(ctx, order):
            continue

        # A refund changes money: "change", with a key Stripe dedupes on, and
        # Stripe forgets keys after 24 hours. Past that a retry could pay
        # twice, so the platform marks it in doubt and tells a person.
        refunded = ctx.call("refund", order, amount, kind="change",
                            key=f"batch{BATCH}-refund-{order}",
                            remembers=STRIPE_REMEMBERS)
        if refunded is ctx.IN_DOUBT:
            # A person has been told; don't email a customer about a refund
            # that may not exist.
            ctx.report(f"Refund for order {order} ({amount}) is in doubt; "
                       f"customer not emailed. Check Stripe and email them if it went through.")
            continue

        # An email can't be recognised as a repeat: "irreversible", so it is
        # never sent twice; if in doubt, the platform tells a person.
        ctx.call("email", order,
                 f"Your refund of {amount} for order {order} is on its way.",
                 kind="irreversible")
