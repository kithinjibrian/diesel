"""Refund return batch 12.

Every order in the batch gets a fresh fraud check and is refunded unless the
check flags it. The customer is emailed once the refund has gone through.
Orders over 500 need a manager's approval first. A decline, or no answer
within 3 days, skips the order.

How the platform's guarantees shape this code:

- Calls run at least once, and a crash can be followed by two days of
  outage. Stripe only remembers a request key for 24 hours, so a refund
  re-sent after an outage could pay out twice. That is why refunds are sent
  with attempts=1. If the one attempt has no recorded result, we don't know
  whether money moved. The workflow says so with ctx.report and doesn't send
  the refund again or email the customer.
- attempts=1 also keeps the fraud check rule. The refund can't be re-sent
  hours or days after the check it relies on.
- Approval requests are sent for every large order before anything waits,
  so the managers' 3 days run side by side, not one after another.
"""

BATCH = 12
APPROVAL_LIMIT = 500             # amounts strictly over this need approval
APPROVAL_WINDOW = 3 * 24 * 3600  # 3 days, in seconds
FRAUD_MAX_AGE = 3600             # a fraud check older than an hour is stale
POLL = 15 * 60                   # how often to look for a manager's answer
FRAUD_POLL = 60                  # how often to look for a pending fraud answer


def _valid_amount(amount):
    # bool is a subclass of int in Python and is never a real amount.
    return isinstance(amount, (int, float)) and not isinstance(amount, bool) and amount > 0


def _fresh_fraud_verdict(ctx, order):
    """Return True if the order looks fraudulent, False if it is clear.

    The check counts from the moment it was asked, not when the answer came.
    """
    while True:
        asked_at = ctx.now()
        verdict = ctx.call("fraud_check", order)
        while verdict is None:
            # No answer yet: wait and ask again. The answer we use counts
            # from when the call that gave it was asked.
            ctx.sleep(FRAUD_POLL)
            asked_at = ctx.now()
            verdict = ctx.call("fraud_check", order)
        if ctx.now() - asked_at <= FRAUD_MAX_AGE:
            # Only a clear False counts as clean. Anything else is treated
            # as fraudulent, to be safe.
            return verdict is not False
        # The check took too long to come back. Ask again.


def _refund(ctx, order, amount, summary):
    if _fresh_fraud_verdict(ctx, order):
        summary["fraud"].append(order)
        return
    # The verdict was less than an hour old when it came back, and the
    # refund goes out straight after it.
    #
    # One gap this can't close: a crash after this check is journaled but
    # before the refund is sent, followed by an outage. On replay ctx.now()
    # gives back the old time, and the refund goes out later on an older
    # check. The platform has no clock reading that a replay doesn't
    # replay, so code can't guard against this.
    try:
        result = ctx.call(
            "refund",
            order,
            amount,
            key="batch-%d-refund-order-%s" % (BATCH, order),
            attempts=1,
        )
    except ctx.ActivityFailed:
        ctx.report(
            "Refund for order %s (amount %s, return batch %d) may or may not "
            "have gone through: the request got no recorded answer. Check "
            "Stripe. If no refund was made, refund it by hand and email the "
            "customer. It has not been retried, so that it can't be paid twice."
            % (order, amount, BATCH)
        )
        summary["unknown"].append(order)
        return
    if result is None:
        # Stripe hasn't confirmed. Sending again could pay twice, and an
        # email could promise money that never comes.
        ctx.report(
            "Refund for order %s (amount %s, return batch %d) was sent but "
            "Stripe gave no answer. Check Stripe, and email the customer by "
            "hand once it has gone through." % (order, amount, BATCH)
        )
        summary["unknown"].append(order)
        return
    summary["refunded"].append(order)
    ctx.call(
        "email",
        order,
        "Your refund of %s for order %s is on its way." % (amount, order),
        key="batch-%d-email-order-%s" % (BATCH, order),
    )


def workflow(ctx):
    summary = {"refunded": [], "fraud": [], "declined": [], "no_answer": [],
               "unknown": [], "invalid": []}

    records = ctx.call("returns", BATCH)
    while records is None:
        ctx.sleep(POLL)
        records = ctx.call("returns", BATCH)
    if not isinstance(records, list):
        ctx.report("Return batch %d: returns() gave something other than a "
                   "list, so nothing was refunded: %r" % (BATCH, records))
        return summary

    # Validate, and refund each order only once even if the batch lists it twice.
    orders = []
    seen = set()
    for rec in records:
        if not isinstance(rec, dict) or "order" not in rec \
                or not _valid_amount(rec.get("amount")):
            ctx.report("Return batch %d: skipped a record that couldn't be "
                       "read: %r" % (BATCH, rec))
            summary["invalid"].append(rec)
            continue
        order = rec["order"]
        if order in seen:
            ctx.report("Return batch %d: order %s is listed more than once. "
                       "It is refunded once only." % (BATCH, order))
            continue
        seen.add(order)
        orders.append((order, rec["amount"]))

    # Send every approval request first, so the 3-day windows overlap.
    pending = {}  # order -> (amount, deadline)
    for order, amount in orders:
        if amount > APPROVAL_LIMIT:
            asked_at = ctx.now()
            ctx.call("ask_manager", order,
                     key="batch-%d-ask-order-%s" % (BATCH, order))
            pending[order] = (amount, asked_at + APPROVAL_WINDOW)

    # Orders that need no approval go straight away.
    for order, amount in orders:
        if amount <= APPROVAL_LIMIT:
            _refund(ctx, order, amount, summary)

    # Wait for the managers. Each pass asks for every outstanding decision
    # once, then sleeps.
    #
    # After an outage, a decision may appear only once we're past the
    # deadline, and we can't tell whether the manager answered in time.
    # An answer that is there is taken as given in time. Only a decision
    # still missing after the deadline counts as "no answer within 3 days".
    while pending:
        for order in list(pending):
            amount, deadline = pending[order]
            answer = ctx.call("decision", order)
            if answer is True:
                del pending[order]
                _refund(ctx, order, amount, summary)
            elif answer is not None:
                # False, or anything that isn't a clear yes, is a decline.
                del pending[order]
                summary["declined"].append(order)
            elif ctx.now() >= deadline:
                del pending[order]
                summary["no_answer"].append(order)
        if pending:
            next_deadline = min(d for _, d in pending.values())
            ctx.sleep(max(1, min(POLL, next_deadline - ctx.now())))

    return summary
