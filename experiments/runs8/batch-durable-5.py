"""Refund return batch 12.

Each order in the batch is refunded and its customer is emailed once the
refund is on its way. Orders over 500 first need a manager's approval: a
decline, or no answer within 3 days of asking, skips the order. Every
refund is preceded by a fraud check no more than an hour old; an order
that looks fraudulent is skipped.

Things this platform can't fully guarantee, and what is done about them:

- A refund call the platform retries on its own could be re-sent days
  later (a crash, then a two-day outage). By then Stripe has forgotten the
  request key (it remembers keys for 24 hours), so the retry would refund
  twice, and it would go out on a fraud check far more than an hour old.
  So refunds are sent with attempts=1, and the workflow retries them
  itself: always with the same key, always after a fresh fraud check, and
  only while the first attempt is safely inside Stripe's 24-hour window.
  Past that window, nobody can tell from here whether the money went out
  (there is no service to ask Stripe about a refund), so a person is told
  to look, and no email is sent.
- The gap between the last ctx.now() reading and the moment a call is
  actually sent can't be bounded: a crash exactly there, then an outage,
  sends the call later than the code believes. The margins below (fraud
  checks used only while under 50 minutes old, Stripe keys only within 23
  hours) cover ordinary delays, not a crash in that exact gap.
- email() is not said to take request keys. A key is passed anyway; if the
  email service ignores it, a crash after the email is sent but before it
  is recorded can make a customer get the email twice. Nothing given here
  can prevent that, and a duplicate email is the lesser harm than none.
"""

BATCH = 12
APPROVAL_LIMIT = 500
APPROVAL_TIMEOUT = 3 * 24 * 60 * 60

# A fraud check must be under an hour old when the refund goes out; the
# 10 minutes kept back cover the time between the check and the send.
FRAUD_CHECK_MAX_AGE = 50 * 60

# Stripe remembers a request key for 24 hours; a retry with the same key
# is only known to be safe well inside that window.
STRIPE_KEY_WINDOW = 23 * 60 * 60

POLL_INTERVAL = 10 * 60
RETRY_INTERVAL = 60


def refund_key(order):
    return "refund-batch%d-order%s" % (BATCH, order)


def fetch_returns(ctx):
    while True:
        orders = ctx.call("returns", BATCH)
        if orders is not None:
            return orders
        ctx.sleep(RETRY_INTERVAL)


def fraud_check(ctx, order):
    """Returns (looks_fraudulent, checked_at).

    checked_at is read before the call, so it is never later than the
    moment the check was really made: the age computed from it is an upper
    bound, which is the safe side.
    """
    while True:
        checked_at = ctx.now()
        verdict = ctx.call("fraud_check", order)
        if verdict is not None:
            return bool(verdict), checked_at
        ctx.sleep(RETRY_INTERVAL)


def refund(ctx, order, amount):
    """Refunds one order. Returns "refunded", "fraud" or "unknown"."""
    first_attempt_at = None
    while True:
        fraudulent, checked_at = fraud_check(ctx, order)
        if fraudulent:
            if first_attempt_at is None:
                return "fraud"
            # An earlier attempt may have gone through before the order
            # started to look fraudulent.
            ctx.report(
                "Order %s now looks fraudulent, but an earlier refund attempt "
                "of %s may already have gone through Stripe (key %s). Please "
                "check it." % (order, amount, refund_key(order))
            )
            return "unknown"

        now = ctx.now()
        if now - checked_at > FRAUD_CHECK_MAX_AGE:
            # Time passed (a crash, an outage) since the check: check again.
            continue

        if first_attempt_at is None:
            # The first send happens at or after this moment, so Stripe's
            # window is measured from no earlier than the real first send.
            first_attempt_at = now
        elif now - first_attempt_at > STRIPE_KEY_WINDOW:
            ctx.report(
                "The refund of %s for order %s may or may not have been made: "
                "attempts got no answer, and Stripe no longer remembers the "
                "request key %s, so retrying could refund twice. Please check "
                "Stripe, refund by hand if needed, and email the customer."
                % (amount, order, refund_key(order))
            )
            return "unknown"

        try:
            result = ctx.call(
                "refund", order, amount, key=refund_key(order), attempts=1
            )
        except ctx.ActivityFailed:
            result = None
        if result is not None:
            return "refunded"
        ctx.sleep(RETRY_INTERVAL)


def refund_and_email(ctx, order, amount):
    outcome = refund(ctx, order, amount)
    if outcome == "refunded":
        ctx.call(
            "email",
            order,
            "Your refund of %s for order %s is on its way." % (amount, order),
            key="refund-email-batch%d-order%s" % (BATCH, order),
        )
    return outcome


def workflow(ctx):
    records = fetch_returns(ctx)

    small = [r for r in records if r["amount"] <= APPROVAL_LIMIT]
    large = [r for r in records if r["amount"] > APPROVAL_LIMIT]

    # Ask for every approval up front, so the managers' 3 days run side by
    # side rather than one order after another.
    deadlines = {}
    for r in large:
        asked_at = ctx.now()
        ctx.call("ask_manager", r["order"], key="ask-batch%d-order%s" % (BATCH, r["order"]))
        deadlines[r["order"]] = asked_at + APPROVAL_TIMEOUT

    outcomes = {}

    # Orders that need no approval go first, while managers decide.
    for r in small:
        outcomes[r["order"]] = refund_and_email(ctx, r["order"], r["amount"])

    # Poll every pending decision each round. Each order is refunded as soon
    # as it is approved, with a fraud check made then, not when it was asked.
    pending = list(large)
    while pending:
        still_pending = []
        for r in pending:
            order = r["order"]
            answer = ctx.call("decision", order)
            if answer is True:
                outcomes[order] = refund_and_email(ctx, order, r["amount"])
            elif answer is False:
                outcomes[order] = "declined"
            elif ctx.now() >= deadlines[order]:
                # No answer within 3 days of asking. (After an outage the
                # first poll may come late; an answer found then is still
                # taken, since there is no way to learn when it was given.)
                outcomes[order] = "no answer"
            else:
                still_pending.append(r)
        pending = still_pending
        if pending:
            ctx.sleep(POLL_INTERVAL)

    return outcomes
