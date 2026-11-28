"""Refund return batch 12: approve big orders, check for fraud, refund, email.

Notes on what the platform does and does not let us guarantee:

- Every call runs at least once, so anything that must not happen twice
  carries an idempotency key. Stripe remembers keys for 24 hours only, so
  the refund is never re-sent with the same key once that window may have
  closed; instead a person is told to check Stripe by hand.
- The refund is sent with attempts=1 so that the platform never re-sends it
  on its own (for example after a two-day outage, when the key would have
  expired and the fraud check would be stale). The workflow re-sends it
  itself, only inside the key's window and only on a fresh fraud check.
- LIMIT: the gap between the last journaled ctx.now() and the moment a call
  actually goes out cannot be bounded. If the machine crashes after the
  freshness check is journaled but before the refund is sent, and stays down,
  the refund goes out on replay on a check older than an hour. Nothing in
  ctx lets a call carry a "not after" time, so this cannot be closed here.
- ask_manager and email are not said to take keys. Keys are passed anyway;
  if they ignore them, a retried call may queue a second approval request or
  send a second email. Both are preferable to never asking / never telling.
"""

BATCH = 12
APPROVAL_LIMIT = 500
APPROVAL_WAIT = 3 * 24 * 3600
FRAUD_MAX_AGE = 3600
# Stripe keeps keys 24 hours; stay well inside that.
KEY_WINDOW = 23 * 3600
POLL = 15 * 60
RETRY = 60


def _wait_for(ctx, name, *args, key=None):
    """Call a service until it answers (None means not answered yet)."""
    while True:
        answer = ctx.call(name, *args, key=key)
        if answer is not None:
            return answer
        ctx.sleep(RETRY)


def _fraud_check(ctx, order):
    """Return (fraudulent, checked_at). checked_at is taken before the call,
    so the check is at least as fresh as it says."""
    while True:
        checked_at = ctx.now()
        result = ctx.call("fraud_check", order)
        if result is not None:
            return bool(result), checked_at
        ctx.sleep(RETRY)


def _await_decision(ctx, order, asked_at):
    """The manager's answer: True, False, or None if none within 3 days."""
    deadline = asked_at + APPROVAL_WAIT
    while ctx.now() < deadline:
        answer = ctx.call("decision", order)
        if answer is not None:
            return bool(answer)
        ctx.sleep(max(1, min(POLL, deadline - ctx.now())))
    # One last look at or after the deadline: if we were down (an outage, or
    # this order waited behind others), an answer given in time is still
    # there. It may also have come slightly late; we can't tell when.
    answer = ctx.call("decision", order)
    return None if answer is None else bool(answer)


def _refund(ctx, order, amount, fraud, checked_at):
    """Refund on a fresh fraud check. Returns "refunded", "fraud",
    "declined" or "unknown" (a person has been told)."""
    key = "batch%d-refund-%s" % (BATCH, order)
    first_sent = None
    while True:
        if ctx.now() - checked_at > FRAUD_MAX_AGE:
            fraud, checked_at = _fraud_check(ctx, order)
        if fraud:
            if first_sent is not None:
                ctx.report(
                    "Order %s now looks fraudulent, but an earlier refund "
                    "attempt of %s may have gone through. Check Stripe "
                    "(key %s)." % (order, amount, key))
                return "unknown"
            return "fraud"
        now = ctx.now()
        if first_sent is None:
            first_sent = now
        elif now - first_sent > KEY_WINDOW:
            ctx.report(
                "Refund of %s for order %s may or may not have been made, "
                "and Stripe no longer remembers key %s. Check Stripe and "
                "refund by hand if needed (and email the customer)."
                % (amount, order, key))
            return "unknown"
        try:
            result = ctx.call("refund", order, amount, key=key, attempts=1)
        except ctx.ActivityFailed:
            result = None
        if result is False:
            ctx.report("Stripe declined the refund of %s for order %s."
                       % (amount, order))
            return "declined"
        if result is not None:
            return "refunded"
        ctx.sleep(RETRY)


def workflow(ctx):
    orders = _wait_for(ctx, "returns", BATCH)

    items = []
    for record in orders:
        if not isinstance(record, dict) or "order" not in record \
                or not isinstance(record.get("amount"), (int, float)):
            ctx.report("Batch %d has a malformed record, skipped: %r"
                       % (BATCH, record))
            continue
        items.append((record["order"], record["amount"]))

    # Ask for every approval up front, so the 3-day waits run side by side
    # instead of one after another.
    asked = {}
    for order, amount in items:
        if amount > APPROVAL_LIMIT:
            asked_at = ctx.now()
            ctx.call("ask_manager", order,
                     key="batch%d-ask-%s" % (BATCH, order))
            asked[order] = asked_at

    results = {}
    for order, amount in items:
        if order in asked:
            approved = _await_decision(ctx, order, asked[order])
            if not approved:
                results[order] = "declined by manager" if approved is False \
                    else "no manager answer in 3 days"
                continue

        # The fraud check comes after any approval wait, right before the
        # refund, so it is as fresh as it can be.
        fraud, checked_at = _fraud_check(ctx, order)
        outcome = _refund(ctx, order, amount, fraud, checked_at)
        results[order] = outcome
        if outcome != "refunded":
            continue

        ctx.call("email", order,
                 "Your refund of %s for order %s is on its way." % (amount, order),
                 key="batch%d-email-%s" % (BATCH, order))

    return results
