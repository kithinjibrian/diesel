"""Refund return batch 12: approval for orders over 500, a fresh fraud check
before each refund, then one email per refunded customer.

Everything the program has done is kept in ctx.store, one entry per order, so
a restart from the top skips what is finished and picks up what is not.
"""

BATCH = 12
APPROVAL_LIMIT = 500
APPROVAL_WAIT = 3 * 86_400      # the manager has 3 days to answer
FRAUD_MAX_AGE = 3_600           # never refund on a fraud check over an hour old
# Stripe remembers keys for 24 hours; stop retrying a little before that, so a
# retry is never treated as a new refund.
KEY_WINDOW = 23 * 3_600
POLL = 600
RETRY = 60


def main(ctx):
    # The batch's contents are read once and kept, so every run (and every
    # restart) works through the same orders and amounts.
    orders = ctx.store.get("orders")
    if orders is None:
        orders = read(ctx, "returns", BATCH)
        ctx.store.put("orders", orders)

    for item in orders:
        process(ctx, item["order"], item["amount"])


def read(ctx, name, *args):
    """A call that changes nothing: safe to repeat until it answers."""
    while True:
        try:
            return ctx.call(name, *args)
        except ctx.Unknown:
            ctx.sleep(RETRY)


def process(ctx, order, amount):
    p = f"b{BATCH}-order-{order}"
    outcome = ctx.store.get(p + "-outcome")
    # skipped-declined, skipped-fraud and needs-person are final for this program.
    if outcome is not None and outcome != "refunded":
        return

    if outcome is None:
        if amount > APPROVAL_LIMIT and not approved(ctx, p, order):
            ctx.store.put(p + "-outcome", "skipped-declined")
            return
        result = refund(ctx, p, order, amount)
        ctx.store.put(p + "-outcome", result)
        if result != "refunded":
            return

    send_email(ctx, p, order)


def approved(ctx, p, order):
    """The manager's answer; False if declined or no answer within 3 days."""
    decided = ctx.store.get(p + "-approval")
    if decided is not None:
        return decided

    # ask_manager can't recognise a repeat: mark it as being sent (with the
    # start of the wait, in one put), send it, then mark it sent.
    ask = ctx.store.get(p + "-ask")
    if ask is None:
        ask = {"state": "sending", "at": ctx.now()}
        ctx.store.put(p + "-ask", ask)
        try:
            ctx.call("ask_manager", order)
            ask = {"state": "sent", "at": ask["at"]}
        except ctx.Unknown:
            ask = {"state": "unknown", "at": ask["at"]}
            ctx.report(f"the approval request for order {order} may not have reached the managers")
        ctx.store.put(p + "-ask", ask)
    elif ask["state"] == "sending":
        # Crashed mid-send: it may or may not have gone. Don't send again.
        ask = {"state": "unknown", "at": ask["at"]}
        ctx.store.put(p + "-ask", ask)
        ctx.report(f"the approval request for order {order} may not have reached the managers")

    # The deadline counts from the stored time of asking, so a restart or an
    # outage does not restart the clock.
    asked_at = ask["at"]
    while True:
        try:
            answer = ctx.call("decision", order)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            ctx.store.put(p + "-approval", bool(answer))
            return bool(answer)
        waited = ctx.now() - asked_at
        if waited >= APPROVAL_WAIT:
            ctx.store.put(p + "-approval", False)
            return False
        ctx.sleep(min(POLL, APPROVAL_WAIT - waited))


def fresh_fraud_check(ctx, p, order):
    """True if the order looks fraudulent, from a check at most an hour old."""
    check = ctx.store.get(p + "-fraud")
    if check is None or ctx.now() - check["at"] > FRAUD_MAX_AGE:
        fraudulent = read(ctx, "fraud_check", order)
        check = {"fraudulent": bool(fraudulent), "at": ctx.now()}
        ctx.store.put(p + "-fraud", check)
    return check["fraudulent"]


def refund(ctx, p, order, amount):
    """Refund once, keyed by order; returns the order's outcome."""
    key = f"refund-batch{BATCH}-order-{order}"
    attempt = ctx.store.get(p + "-refund")   # set before the first refund call
    while True:
        # Checked before every attempt: a retry after a long gap might be the
        # one Stripe actually carries out, so it needs a fresh check too.
        if fresh_fraud_check(ctx, p, order):
            if attempt is None:
                return "skipped-fraud"
            ctx.report(f"order {order} now looks fraudulent, but an earlier refund "
                       f"attempt of {amount} may have gone through: please check")
            return "needs-person"

        if attempt is None:
            attempt = {"first_at": ctx.now()}
            ctx.store.put(p + "-refund", attempt)
        elif ctx.now() - attempt["first_at"] > KEY_WINDOW:
            # Stripe may have forgotten the key: a retry could refund twice.
            ctx.report(f"the refund of {amount} for order {order} may or may not have "
                       f"been made, and it is too late to retry it safely: please check")
            return "needs-person"

        try:
            ctx.call("refund", order, amount, key=key)
            return "refunded"
        except ctx.Unknown:
            ctx.sleep(RETRY)     # retry with the same key: done at most once


def send_email(ctx, p, order):
    """The customer's email, never sent twice."""
    state = ctx.store.get(p + "-email")
    if state is None:
        ctx.store.put(p + "-email", "sending")
        try:
            ctx.call("email", order, f"Your refund for order {order} is on its way.")
            ctx.store.put(p + "-email", "sent")
        except ctx.Unknown:
            ctx.store.put(p + "-email", "unknown")
            ctx.report(f"the refund email for order {order} may not have gone")
    elif state == "sending":
        ctx.store.put(p + "-email", "unknown")
        ctx.report(f"the refund email for order {order} may not have gone")
