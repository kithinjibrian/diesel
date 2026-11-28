"""Refund every order in return batch 12, emailing each customer once their
refund is on its way.

- Orders over 500 need a manager's approval; a decline, or no answer within
  3 days of asking, skips the order.
- Every refund is preceded by a fraud check no more than an hour old; an
  order that looks fraudulent is skipped.
"""

BATCH = 12

APPROVAL_LIMIT = 500
APPROVAL_WINDOW = 3 * 24 * 3600  # seconds to wait for a manager's answer
POLL_EVERY = 10 * 60  # how often to look for the manager's answer
FRAUD_CHECK_MAX_AGE = 3600  # a fraud check older than this is not trusted
STRIPE_REMEMBERS = 24 * 3600  # Stripe remembers request keys for 24 hours


def await_approval(ctx, order):
    """Ask a manager about `order` and wait for the answer.

    Returns True if approved, False if declined or unanswered in 3 days.
    """
    # Putting a request in the queue creates something, so it is a "change";
    # a key per order means a retry after a lost reply doesn't queue it twice
    # (if the queue honours keys).
    ctx.call("ask_manager", order, kind="change", key=f"ask-{BATCH}-{order}")
    deadline = ctx.now() + APPROVAL_WINDOW

    while True:
        answer = ctx.call("decision", order, kind="read")
        if answer is not None:
            return answer is True
        now = ctx.now()
        if now >= deadline:
            # Read once more at or after the deadline and only then give up.
            # Limitation: after an outage, this last read may see an answer the
            # manager gave after the 3 days; `decision` doesn't say when it was
            # given, so that can't be told apart from a timely answer.
            return False
        ctx.sleep(min(POLL_EVERY, deadline - now))


def fresh_fraud_verdict(ctx, order):
    """Check `order` for fraud and return (looks_fraudulent, checked_at).

    `checked_at` is taken before the check is asked, so the check's age is
    never underestimated.
    """
    checked_at = ctx.now()
    verdict = ctx.call("fraud_check", order, kind="read")
    return verdict is True, checked_at


def refund_order(ctx, order, amount):
    """Fraud-check and refund one order; email the customer if it went out."""
    while True:
        fraudulent, checked_at = fresh_fraud_verdict(ctx, order)
        if fraudulent:
            ctx.report(f"Order {order} skipped: the fraud check flagged it.")
            return
        # Checks are cheap reads: if this one is already too old by the time
        # we're about to refund (e.g. the workflow was down in between), ask
        # again rather than refund on it.
        if ctx.now() - checked_at <= FRAUD_CHECK_MAX_AGE:
            break

    # Limitation: the platform journals clock readings, so if the machine
    # crashes between the age test above and the refund being sent, and stays
    # down for over an hour, the replay sees the old time and sends the refund
    # on a check that is now stale. Nothing in `ctx` reads the live clock on
    # replay or ties a call to a deadline, so this gap can't be closed here.

    # A refund moves money: a "change", with a key Stripe recognises for 24
    # hours. Past that, the platform won't resend it (it could pay twice) and
    # instead tells a person and answers IN_DOUBT.
    result = ctx.call(
        "refund",
        order,
        amount,
        kind="change",
        key=f"refund-{BATCH}-{order}",
        remembers=STRIPE_REMEMBERS,
    )
    if result is ctx.IN_DOUBT:
        # We don't know the refund is on its way, so we don't tell the
        # customer it is. A person has been told about the refund already.
        ctx.report(
            f"Order {order}: refund of {amount} is in doubt, so the customer "
            "was not emailed. Check Stripe, and email them if it went out."
        )
        return

    # An email can't be recognised as a repeat, so it must never go twice.
    sent = ctx.call(
        "email",
        order,
        f"Your refund of {amount} for order {order} is on its way.",
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        # The platform has already told a person; nothing more to do here.
        pass


def workflow(ctx):
    orders = ctx.call("returns", BATCH, kind="read") or []

    for record in orders:
        order = record["order"]
        amount = record["amount"]

        if amount > APPROVAL_LIMIT and not await_approval(ctx, order):
            ctx.report(
                f"Order {order} ({amount}) skipped: the manager declined it "
                "or didn't answer within 3 days."
            )
            continue

        # The fraud check comes after approval, which can take days, so the
        # check is fresh when the refund is sent.
        refund_order(ctx, order, amount)
