"""Refund the orders of return batch 12, emailing each customer once their
refund is on its way.

- Orders over 500 need a manager's approval; a decline, or no answer within
  3 days of asking, skips the order.
- Each refund is preceded by a fraud check no more than an hour old; an order
  that looks fraudulent is skipped.

The workflow is replayed from the top after a crash, so every decision below
depends only on journaled values (call results and ctx.now()).
"""

BATCH = 12
APPROVAL_LIMIT = 500  # orders strictly over this need a manager
APPROVAL_WAIT = 3 * 24 * 3600  # how long a manager has to answer
FRAUD_CHECK_MAX_AGE = 3600  # never refund on an older fraud check
# Stripe remembers request keys for 24 hours. A refund retried with the same
# key inside that window is recognised as a repeat; after it, a retry could
# refund twice. Keep an hour's margin for clock skew and slow requests.
STRIPE_KEY_WINDOW = 24 * 3600 - 3600
POLL_INTERVAL = 15 * 60  # how often to look for answers that haven't come
RETRY_PAUSE = 60  # pause before trying a failed refund again


def _key(kind, order):
    # Deterministic, so a replay or a retry sends the same key.
    return f"return-batch-{BATCH}-{kind}-{order}"


def _answer(ctx, name, *args, **kwargs):
    """Call a read-only service until it answers (it returns None until then).

    Only for calls that are safe to repeat: lookups with no side effects.
    """
    while True:
        result = ctx.call(name, *args, **kwargs)
        if result is not None:
            return result
        ctx.sleep(POLL_INTERVAL)


def _fraud_check(ctx, order):
    """Check the order for fraud; returns (looks_fraudulent, checked_at).

    checked_at is read *before* the call: if a crash and an outage delay the
    answer, the check is treated as older, never as fresher, than it is.
    """
    checked_at = ctx.now()
    flagged = _answer(ctx, "fraud_check", order)
    return bool(flagged), checked_at


def _refund(ctx, order, amount):
    """Refund one order after a fresh fraud check.

    Returns "refunded", "fraud" or "unknown" (a refund may or may not have
    happened and a person has been told).
    """
    key = _key("refund", order)
    # When the first refund request for this order went out; None until then.
    first_sent = None
    while True:
        flagged, checked_at = _fraud_check(ctx, order)
        if flagged:
            if first_sent is None:
                return "fraud"
            # An earlier refund attempt may have gone through before the
            # check started saying fraud; we can't tell, so a person must.
            ctx.report(
                f"Order {order}: a refund of {amount} may have been made "
                f"(request key {key}), but a later fraud check now flags the "
                f"order. Check Stripe and decide what to do."
            )
            return "unknown"

        # Read the clock right before sending: a crash and a two-day outage
        # may lie between the fraud check and this point.
        now = ctx.now()
        if now - checked_at > FRAUD_CHECK_MAX_AGE:
            continue  # the check went stale; check again

        if first_sent is not None and now - first_sent > STRIPE_KEY_WINDOW:
            # Stripe may have forgotten the key, so a retry could refund a
            # second time. Stop and hand it to a person.
            ctx.report(
                f"Order {order}: the refund of {amount} was sent (request key "
                f"{key}) but no answer was recorded, and it is now too late "
                f"to retry safely. Check Stripe: refund it by hand if it "
                f"wasn't done, and email the customer."
            )
            return "unknown"
        if first_sent is None:
            first_sent = now

        # attempts=1: the platform must not resend this on its own, because
        # after a crash and an outage its resend would go out on a stale
        # fraud check and possibly after Stripe forgot the key. We retry
        # ourselves, above, with a fresh check and the same key.
        try:
            ctx.call("refund", order, amount, key=key, attempts=1)
            return "refunded"
        except ctx.ActivityFailed:
            ctx.sleep(RETRY_PAUSE)


def _email(ctx, order):
    """Email the customer that their refund is on its way, at most once."""
    # attempts=1 because the email service isn't said to honour keys: a resend
    # could email the customer twice. A key is passed in case it does. If the
    # send can't be confirmed, a person checks rather than risking a duplicate.
    try:
        ctx.call(
            "email",
            order,
            f"Your refund for order {order} is on its way.",
            key=_key("email", order),
            attempts=1,
        )
    except ctx.ActivityFailed:
        ctx.report(
            f"Order {order}: refunded, but the email to the customer may not "
            f"have been sent. Check, and send it if it wasn't."
        )


def _refund_and_email(ctx, order, amount, outcome):
    result = _refund(ctx, order, amount)
    outcome[order] = result
    if result == "refunded":
        _email(ctx, order)


def workflow(ctx):
    records = _answer(ctx, "returns", BATCH)

    # Keep each order once, in the batch's order: a duplicate line must not
    # mean a second refund (the refund key would also dedupe it within 24h).
    orders = []
    seen = set()
    for record in records:
        order = record["order"]
        if order in seen:
            continue
        seen.add(order)
        orders.append((order, record["amount"]))

    outcome = {}

    # Ask every manager approval up front, so the waits run side by side
    # rather than one order's three days after another's.
    pending = {}  # order -> (amount, deadline)
    for order, amount in orders:
        if amount > APPROVAL_LIMIT:
            # The clock is read before asking: the deadline never starts
            # later than the request could have reached the queue.
            asked_at = ctx.now()
            ctx.call("ask_manager", order, key=_key("ask", order))
            pending[order] = (amount, asked_at + APPROVAL_WAIT)

    # Orders that need no approval are refunded straight away.
    for order, amount in orders:
        if amount <= APPROVAL_LIMIT:
            _refund_and_email(ctx, order, amount, outcome)

    # Then wait for the managers, refunding each approved order as soon as
    # its answer comes, with a fraud check made at that moment.
    while pending:
        for order in sorted(pending):
            amount, deadline = pending[order]
            answer = ctx.call("decision", order)
            if answer is True:
                del pending[order]
                _refund_and_email(ctx, order, amount, outcome)
            elif answer is False:
                del pending[order]
                outcome[order] = "declined"
            elif ctx.now() >= deadline:
                # Still no answer after 3 days: skip.
                # Limit: after an outage this first look may come late; an
                # answer found then is taken, since decision() doesn't say
                # when the manager answered.
                del pending[order]
                outcome[order] = "no answer"
        if pending:
            now = ctx.now()
            soonest = min(deadline for _, deadline in pending.values())
            ctx.sleep(max(1, min(POLL_INTERVAL, soonest - now)))

    return outcome
