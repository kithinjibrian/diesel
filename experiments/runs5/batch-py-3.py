"""Refund the orders of return batch 12, emailing each customer once
their refund is on its way.

The program can crash anywhere and restarts from the top of main(ctx),
so every step's progress lives in ctx.store, one record per order, and
every call that changes the world carries an idempotency key.
"""

BATCH = 12
APPROVAL_LIMIT = 500
APPROVAL_WAIT = 3 * 24 * 3600
# A fraud check is good for an hour; leave a margin for the time
# between checking and the refund reaching Stripe.
FRAUD_FRESH = 3600 - 300
# Stripe remembers a key for 24 hours. Past that, a retry with the same
# key could refund twice, so stop retrying well before it.
KEY_WINDOW = 23 * 3600
POLL = 60


def main(ctx):
    orders = ctx.store.get("batch12:orders")
    if orders is None:
        orders = wait_for(ctx, "returns", BATCH)
        # Fix the list once, so a restart works on the same orders.
        ctx.store.put("batch12:orders", orders)

    for rec in orders:
        handle(ctx, rec["order"], rec["amount"])

    ctx.store.put("batch12:done", True)


def wait_for(ctx, name, *args, key=None):
    """Call a service until it answers. Only for calls that are safe to
    repeat: reads, or writes the service recognises by their key."""
    while True:
        try:
            answer = ctx.call(name, *args, key=key)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            return answer
        ctx.sleep(POLL)


def save(ctx, k, st):
    ctx.store.put(k, dict(st))


def finish(ctx, k, st, outcome, message=None):
    if message is not None:
        ctx.report(message)
    st["outcome"] = outcome
    save(ctx, k, st)


def handle(ctx, order, amount):
    k = "batch12:order:%s" % order
    st = ctx.store.get(k) or {}
    if st.get("outcome"):
        return

    if amount > APPROVAL_LIMIT and not st.get("approved"):
        if not approve(ctx, k, st, order):
            return

    if not st.get("refunded"):
        if not refund(ctx, k, st, order, amount):
            return

    if not st.get("emailed"):
        wait_for(
            ctx,
            "email",
            order,
            "Your refund of %s for order %s is on its way." % (amount, order),
            key="batch12-email-%s" % order,
        )
        st["emailed"] = True
        save(ctx, k, st)

    finish(ctx, k, st, "refunded")


def approve(ctx, k, st, order):
    """True once the manager approves; otherwise records the skip."""
    if "asked_at" not in st:
        # The deadline runs from the first time we asked, and must not
        # move when a restart asks again.
        st["asked_at"] = ctx.now()
        save(ctx, k, st)
    if not st.get("asked"):
        while True:
            try:
                ctx.call("ask_manager", order, key="batch12-ask-%s" % order)
                break
            except ctx.Unknown:
                ctx.sleep(POLL)
        st["asked"] = True
        save(ctx, k, st)

    deadline = st["asked_at"] + APPROVAL_WAIT
    while True:
        try:
            answer = ctx.call("decision", order)
        except ctx.Unknown:
            answer = None
        now = ctx.now()
        if answer is not None:
            if now > deadline:
                # Seen only after the deadline (we were down): it may or
                # may not have come within 3 days, so a person decides.
                finish(ctx, k, st, "skipped-late",
                       "Order %s: the manager's answer (%s) was seen only "
                       "after the 3-day deadline; skipped. Check whether it "
                       "came in time and refund by hand if so." % (order, answer))
                return False
            if answer is True:
                st["approved"] = True
                save(ctx, k, st)
                return True
            finish(ctx, k, st, "skipped-declined")
            return False
        if now >= deadline:
            finish(ctx, k, st, "skipped-no-answer")
            return False
        ctx.sleep(min(POLL * 10, deadline - now))


def refund(ctx, k, st, order, amount):
    """True once Stripe confirms the refund; otherwise records why not."""
    key = "batch12-refund-%s" % order
    while True:
        now = ctx.now()
        sent_at = st.get("refund_sent_at")
        if sent_at is not None and now - sent_at >= KEY_WINDOW:
            finish(ctx, k, st, "review",
                   "Order %s: a refund of %s was sent at %s but never "
                   "confirmed, and Stripe has forgotten its key. Check Stripe "
                   "before refunding by hand." % (order, amount, sent_at))
            return False

        fraud_at = st.get("fraud_at")
        if fraud_at is None or now - fraud_at > FRAUD_FRESH:
            st["fraud"] = wait_for(ctx, "fraud_check", order)
            st["fraud_at"] = ctx.now()
            save(ctx, k, st)
            if st["fraud"]:
                if sent_at is not None:
                    finish(ctx, k, st, "review",
                           "Order %s now looks fraudulent, but a refund for it "
                           "was already sent and never confirmed. Check Stripe."
                           % order)
                else:
                    finish(ctx, k, st, "skipped-fraud")
                return False
            # The check took time; go round and re-test both clocks.
            continue

        if sent_at is None:
            # Recorded before sending: after a crash we know a refund may
            # be out there, and how long its key stays good.
            st["refund_sent_at"] = now
            save(ctx, k, st)

        try:
            answer = ctx.call("refund", order, amount, key=key)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            st["refunded"] = True
            save(ctx, k, st)
            return True
        ctx.sleep(POLL)
