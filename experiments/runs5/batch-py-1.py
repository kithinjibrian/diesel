"""Refund return batch 12: approval for large orders, a fresh fraud check
before each refund, and an email once the refund is on its way.

The program can crash anywhere and be restarted from the top, possibly after
a two-day outage, so every order's progress lives in ctx.store and every step
is written so that running it again is safe (or, where it can't be, a person
is told instead of guessing).
"""

BATCH = 12
APPROVAL_LIMIT = 500  # orders strictly over this need a manager
APPROVAL_WAIT = 3 * 24 * 3600  # no answer within 3 days: skip
FRAUD_MAX_AGE = 3600  # never refund on a fraud check older than this
# Stripe remembers a request key for 24 hours. Past that, retrying with the
# same key could refund twice, so stop retrying well before it runs out.
KEY_SAFE_WINDOW = 23 * 3600
POLL = 300  # seconds between rounds while something is still waiting

ORDERS_KEY = "batch12:orders"


def order_key(order):
    return "batch12:order:%s" % order


def main(ctx):
    orders = load_orders(ctx)
    if orders is None:
        return
    while True:
        unfinished = 0
        for rec in orders:
            if not advance(ctx, rec["order"], rec["amount"]):
                unfinished += 1
        if unfinished == 0:
            break
        ctx.sleep(POLL)
    ctx.store.put("batch12:finished", True)


def load_orders(ctx):
    """The batch's orders, fetched once and kept, so a restart works on the
    same list the first run saw."""
    orders = ctx.store.get(ORDERS_KEY)
    if orders is not None:
        return orders
    while True:
        try:
            got = ctx.call("returns", BATCH)
        except ctx.Unknown:
            got = None  # reading is safe to repeat
        if got is not None:
            break
        ctx.sleep(POLL)
    orders = []
    for rec in got:
        if not isinstance(rec, dict) or "order" not in rec or "amount" not in rec:
            ctx.report("Return batch %d has a malformed record, left out: %r" % (BATCH, rec))
            continue
        orders.append({"order": rec["order"], "amount": rec["amount"]})
    ctx.store.put(ORDERS_KEY, orders)
    return orders


def save(ctx, order, st):
    ctx.store.put(order_key(order), st)


def advance(ctx, order, amount):
    """Moves one order as far as it can go now. True once it is finished
    (refunded and emailed, skipped, or handed to a person)."""
    st = ctx.store.get(order_key(order))
    if st is None:
        st = {"state": "new"}

    if st["state"] == "new":
        if amount > APPROVAL_LIMIT:
            st = {"state": "asking", "first_ask_at": ctx.now()}
        else:
            st = {"state": "cleared"}
        save(ctx, order, st)

    if st["state"] == "asking":
        # ask_manager takes no key: a crash or lost reply here may mean the
        # request is already queued. Asking again risks a duplicate request
        # in the queue, which is harmless; never asking would leave the order
        # to time out, which is not.
        try:
            ack = ctx.call("ask_manager", order)
        except ctx.Unknown:
            ack = None
        if ack is None:
            # Not confirmed yet. Still bound by the deadline from the first try.
            if ctx.now() - st["first_ask_at"] > APPROVAL_WAIT:
                return skip(ctx, order, st, "no manager answer within 3 days")
            return False
        st = {"state": "waiting", "deadline": ctx.now() + APPROVAL_WAIT}
        save(ctx, order, st)

    if st["state"] == "waiting":
        try:
            answer = ctx.call("decision", order)
        except ctx.Unknown:
            answer = None
        if answer is None:
            if ctx.now() > st["deadline"]:
                return skip(ctx, order, st, "no manager answer within 3 days")
            return False
        if answer is False:
            return skip(ctx, order, st, "manager declined")
        if ctx.now() > st["deadline"]:
            # An approval seen only after the deadline (we may have been down)
            # can't be shown to have come within 3 days: follow the rule, but
            # let a person know in case it did.
            ctx.report(
                "Order %s: manager approval found after the 3-day deadline; "
                "skipped. Refund by hand if it was given in time." % order
            )
            return skip(ctx, order, st, "approval seen after deadline")
        st = {"state": "cleared"}
        save(ctx, order, st)

    if st["state"] == "cleared":
        fraud = fraud_check(ctx, order, st)
        if fraud is None:
            return False
        if fraud:
            return skip(ctx, order, st, "fraud check flagged it")
        # Recorded before the refund is sent: from here on a restart can't
        # tell whether Stripe got the request.
        st["state"] = "refunding"
        st["refund_first_at"] = ctx.now()
        save(ctx, order, st)

    if st["state"] == "refunding":
        if ctx.now() - st["refund_first_at"] > KEY_SAFE_WINDOW:
            # Stripe may have forgotten the key: a retry could refund twice.
            ctx.report(
                "Order %s: a refund of %s may or may not have gone through, and "
                "it's too late to retry safely. Check Stripe and finish by hand."
                % (order, amount)
            )
            return to_review(ctx, order, st, "refund outcome unknown")
        if ctx.now() - st.get("fraud_at", 0) > FRAUD_MAX_AGE:
            fraud = fraud_check(ctx, order, st)
            if fraud is None:
                return False
            if fraud:
                # An earlier attempt may already have refunded it.
                ctx.report(
                    "Order %s now looks fraudulent, and an earlier refund of %s "
                    "may or may not have gone through. Check Stripe." % (order, amount)
                )
                return to_review(ctx, order, st, "fraud after refund attempt")
        try:
            result = ctx.call(
                "refund", order, amount, key="batch%d-refund-%s" % (BATCH, order)
            )
        except ctx.Unknown:
            return False  # retried with the same key next round
        if result is None:
            return False
        st["state"] = "refunded"
        st["refund"] = result
        save(ctx, order, st)

    if st["state"] == "refunded":
        st["state"] = "emailing"
        save(ctx, order, st)
        text = "Your refund of %s for order %s is on its way." % (amount, order)
        try:
            sent = ctx.call(
                "email", order, text, key="batch%d-email-%s" % (BATCH, order)
            )
        except ctx.Unknown:
            sent = None
        if sent is not None:
            st["state"] = "done"
            save(ctx, order, st)
            return True
        # Fall through: the email may or may not have gone out.

    if st["state"] == "emailing":
        # The email service may not take keys, so sending again could email
        # the customer twice. Leave it to a person.
        ctx.report(
            "Order %s: refunded, but we can't tell whether the customer was "
            "emailed. Check and email them if not." % order
        )
        return to_review(ctx, order, st, "email outcome unknown")

    return st["state"] in ("done", "skipped", "review")


def fraud_check(ctx, order, st):
    """A fresh fraud check, saved with its time. None if no answer yet."""
    try:
        fraud = ctx.call("fraud_check", order)
    except ctx.Unknown:
        return None  # a read: safe to ask again
    if fraud is None:
        return None
    st["fraud"] = fraud
    st["fraud_at"] = ctx.now()
    save(ctx, order, st)
    return fraud


def skip(ctx, order, st, reason):
    st["state"] = "skipped"
    st["reason"] = reason
    save(ctx, order, st)
    return True


def to_review(ctx, order, st, reason):
    st["state"] = "review"
    st["reason"] = reason
    save(ctx, order, st)
    return True
