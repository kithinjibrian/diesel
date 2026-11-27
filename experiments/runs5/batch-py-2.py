"""Refund return batch 12.

The program can crash anywhere and is started again from the top, so every
order's progress lives in ctx.store and every step checks it first. Each
order moves through states:

    new -> (asked -> approved | skipped) -> checked -> refunding
        -> refunded -> emailing -> done
    or -> skipped / review (a person must look)
"""

BATCH = 12
APPROVAL_LIMIT = 500
APPROVAL_WAIT = 3 * 24 * 3600      # no manager answer within this: skip
FRAUD_MAX_AGE = 3600               # never refund on an older fraud check
# Stripe remembers request keys for 24 hours. Retrying a refund with the
# same key is only safe well inside that window; past it a retry could pay
# twice. The margin covers the time between our clock read and the request.
REFUND_KEY_SAFE = 23 * 3600
POLL = 300


def read(ctx, name, *args):
    """Calls a service that only reads, so repeating it is harmless.
    Retries an unknown reply, and waits while it hasn't answered yet."""
    while True:
        try:
            answer = ctx.call(name, *args)
        except ctx.Unknown:
            ctx.sleep(POLL)
            continue
        if answer is not None:
            return answer
        ctx.sleep(POLL)


def state_key(order):
    return "batch%d:order:%d" % (BATCH, order)


def load(ctx, order):
    return ctx.store.get(state_key(order), {"state": "new"})


def save(ctx, order, st):
    ctx.store.put(state_key(order), st)


def orders(ctx):
    # The batch's list is fetched once and kept, so a restart works on the
    # same orders and amounts even if the service's answer changes.
    key = "batch%d:orders" % BATCH
    saved = ctx.store.get(key)
    if saved is None:
        records = read(ctx, "returns", BATCH)
        saved = [{"order": r["order"], "amount": r["amount"]} for r in records]
        ctx.store.put(key, saved)
    return saved


def ask(ctx, order, st):
    """Puts the approval request in the queue, once."""
    if st["state"] == "new":
        # The deadline starts before the request is sent: a crash after
        # sending must not give the manager a fresh three days.
        st = {"state": "asking", "asked_at": ctx.now()}
        save(ctx, order, st)
    if st["state"] == "asking":
        # Crashed or unknown reply while asking: we can't tell whether the
        # request reached the queue. Asking again with the same key at
        # worst leaves a duplicate request; not asking could leave none.
        while True:
            try:
                ctx.call("ask_manager", order, key="ask:%d:%d" % (BATCH, order))
                break
            except ctx.Unknown:
                ctx.sleep(POLL)
        st = dict(st, state="asked")
        save(ctx, order, st)
    return st


def await_decision(ctx, order, st):
    """Waits for the manager; approved, declined or timed out."""
    while st["state"] == "asked":
        try:
            answer = ctx.call("decision", order)
        except ctx.Unknown:
            answer = None
        # An answer is taken even if we read it late (after an outage):
        # the manager may well have answered in time while we were down.
        if answer is True:
            st = dict(st, state="approved")
        elif answer is False:
            st = dict(st, state="skipped", why="declined by manager")
        elif ctx.now() - st["asked_at"] >= APPROVAL_WAIT:
            st = dict(st, state="skipped", why="no manager answer in 3 days")
        else:
            left = APPROVAL_WAIT - (ctx.now() - st["asked_at"])
            ctx.sleep(max(1, min(POLL, left)))
            continue
        # Saved at once so a later restart can't flip a skip into a refund.
        save(ctx, order, st)
    return st


def fraud(ctx, order, st):
    """A fresh fraud check; skips the order if it looks fraudulent."""
    flagged = read(ctx, "fraud_check", order)
    # The check's age counts from when its answer arrived.
    checked_at = ctx.now()
    if flagged:
        st = dict(st, state="skipped", why="fraud check flagged it")
    else:
        st = dict(st, state="checked", checked_at=checked_at)
    save(ctx, order, st)
    return st


def refund(ctx, order, amount, st):
    key = "refund:%d:%d" % (BATCH, order)
    while st["state"] in ("checked", "refunding"):
        if st["state"] == "checked":
            if ctx.now() - st["checked_at"] > FRAUD_MAX_AGE:
                st = fraud(ctx, order, st)
                continue
            # Recorded before sending: after a crash we know a refund may
            # have gone out, and when.
            st = dict(st, state="refunding", sent_at=ctx.now())
            save(ctx, order, st)
        else:
            # A refund may already have been sent. Repeating it with the
            # same key is safe only while Stripe still remembers the key.
            if ctx.now() - st["sent_at"] > REFUND_KEY_SAFE:
                st = dict(st, state="review",
                          why="refund may or may not have been made; "
                              "its request key has expired")
                save(ctx, order, st)
                ctx.report("Order %d (batch %d): a refund of %s may or may "
                           "not have been made, and it can no longer be "
                           "safely retried. Check Stripe and refund by hand "
                           "if needed." % (order, BATCH, amount))
                return st
            # If the first request never reached Stripe, this retry is a new
            # refund, so it too needs a fraud check under an hour old.
            if ctx.now() - st["checked_at"] > FRAUD_MAX_AGE:
                flagged = read(ctx, "fraud_check", order)
                if flagged:
                    st = dict(st, state="review",
                              why="refund may have been made before the "
                                  "fraud check flagged it")
                    save(ctx, order, st)
                    ctx.report("Order %d (batch %d): a refund of %s may "
                               "have been made, and a new fraud check now "
                               "flags the order. Check Stripe."
                               % (order, BATCH, amount))
                    return st
                st = dict(st, checked_at=ctx.now())
                save(ctx, order, st)
        try:
            answer = ctx.call("refund", order, amount, key=key)
        except ctx.Unknown:
            ctx.sleep(60)
            continue
        if answer is None:
            ctx.sleep(60)
            continue
        st = dict(st, state="refunded")
        save(ctx, order, st)
    return st


def notify(ctx, order, amount, st):
    if st["state"] == "refunded":
        st = dict(st, state="emailing")
        save(ctx, order, st)
    if st["state"] == "emailing":
        # After a crash here we can't tell whether the email went out; the
        # key lets the service drop a repeat if it can. A second email is
        # a smaller harm than a customer never told.
        text = ("Your return has been received and a refund of %s for "
                "order %d is on its way." % (amount, order))
        while True:
            try:
                ctx.call("email", order, text,
                         key="email:%d:%d" % (BATCH, order))
                break
            except ctx.Unknown:
                ctx.sleep(POLL)
        st = dict(st, state="done")
        save(ctx, order, st)
    return st


def main(ctx):
    batch = orders(ctx)

    # Ask for every approval up front so the managers' three days run side
    # by side, not one order after another.
    for rec in batch:
        if rec["amount"] > APPROVAL_LIMIT:
            ask(ctx, rec["order"], load(ctx, rec["order"]))

    for rec in batch:
        order, amount = rec["order"], rec["amount"]
        st = load(ctx, order)

        if st["state"] == "new" and amount <= APPROVAL_LIMIT:
            st = dict(st, state="approved")
            save(ctx, order, st)
        if st["state"] in ("new", "asking"):
            st = ask(ctx, order, st)
        st = await_decision(ctx, order, st)

        # The fraud check comes after approval, which can take days, so
        # it is still fresh when the refund goes out.
        if st["state"] == "approved":
            st = fraud(ctx, order, st)
        st = refund(ctx, order, amount, st)
        notify(ctx, order, amount, st)
