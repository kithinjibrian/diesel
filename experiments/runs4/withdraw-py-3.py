"""A refund of 400 on order 8812 for customer 77, which needs a manager's approval and
which the customer may withdraw at any time before the refund is made.

Everything the program knows across crashes lives in ctx.store:
  ask            None | "sending" | "sent" | "unknown"   the approval request
  asked_at       when the approval request was (or may have been) sent
  approved       None until the manager decides, then True / False
  withdrawn      True once we have seen the customer withdraw (withdrawal is final)
  refund         None | "sending" | "done"
  refund_at      when the first refund attempt was made (Stripe keeps keys 24 hours)
  outcome        the final result, once reached
"""

ORDER = 8812
CUSTOMER = 77
AMOUNT = 400

WAIT_LIMIT = 3 * 86_400        # wait up to 3 days for the manager
POLL = 600                     # look again every 10 minutes
KEY_LIFETIME = 24 * 3_600      # Stripe remembers request keys for 24 hours
REFUND_KEY = f"refund-{ORDER}"  # names the real-world action; same on every attempt


def main(ctx):
    store = ctx.store

    if store.get("outcome") is not None:
        return store.get("outcome")

    # A refund already under way must be settled before anything else: once it may have
    # been made, a withdrawal no longer stops it.
    if store.get("refund") is not None:
        return finish_refund(ctx)

    if is_withdrawn(ctx):
        return done(ctx, "withdrawn")

    ask_manager(ctx)

    approved = wait_for_decision(ctx)
    if approved is None:
        # Either withdrawn while waiting or the 3 days ran out (outcome already saved).
        return store.get("outcome")
    if not approved:
        return done(ctx, "declined")

    # Approved. The withdrawal flag is a fact that changes at any time: check it again
    # right before refunding, not from an earlier poll.
    if is_withdrawn(ctx):
        return done(ctx, "withdrawn")

    # Note: a withdrawal that lands between this check and Stripe making the refund can't
    # be caught with the services given (there is no atomic "refund unless withdrawn");
    # the window is as small as we can make it.
    store.put("refund", "sending")
    store.put("refund_at", ctx.now())
    return finish_refund(ctx)


def is_withdrawn(ctx):
    """Whether the customer has withdrawn. Once seen, it stays withdrawn in the store, so a
    restart never refunds a request the customer took back."""
    if ctx.store.get("withdrawn"):
        return True
    if ctx.call("withdrawn", ORDER):
        ctx.store.put("withdrawn", True)
        return True
    return False


def ask_manager(ctx):
    """Puts the approval request in the managers' queue, at most once.

    The task doesn't say whether ask_manager recognises a repeat, so it is treated as a call
    that can't: we pass a key in case it does, but never send it twice ourselves.
    """
    store = ctx.store
    state = store.get("ask")
    if state == "sent":
        return
    if state is None:
        store.put("ask", "sending")
        store.put("asked_at", ctx.now())
        try:
            ctx.call("ask_manager", ORDER, key=f"ask-manager-{ORDER}")
            store.put("ask", "sent")
            return
        except ctx.Unknown:
            store.put("ask", "unknown")
            state = "unknown"
    # "sending" (crashed mid-call) or "unknown": we can't tell whether it reached the queue.
    # Don't send again; tell a person and keep waiting for a decision until the deadline.
    if state in ("sending", "unknown") and not store.get("ask_reported"):
        ctx.report(f"the approval request for order {ORDER} (refund {AMOUNT} to customer "
                   f"{CUSTOMER}) may not have reached the managers' queue; please check")
        store.put("ask_reported", True)


def wait_for_decision(ctx):
    """True / False once the manager decides; None if the customer withdrew or 3 days
    passed (the outcome is saved in that case). The clock starts at asked_at, kept in the
    store, so a restart doesn't restart it."""
    store = ctx.store
    approved = store.get("approved")
    if approved is not None:
        return approved
    asked_at = store.get("asked_at")
    while True:
        if is_withdrawn(ctx):
            done(ctx, "withdrawn")
            return None
        answer = ctx.call("decision", ORDER)
        if answer is not None:
            # If a long outage hid the moment the manager answered, we accept an answer we
            # find on the first look after it: it may well have come within the 3 days.
            store.put("approved", bool(answer))
            return bool(answer)
        if ctx.now() - asked_at > WAIT_LIMIT:
            done(ctx, "no decision in 3 days")
            ctx.report(f"no manager decision on the refund for order {ORDER} within 3 days; "
                       f"the request was not refunded")
            return None
        ctx.sleep(POLL)


def finish_refund(ctx):
    """Makes the refund with the same key on every attempt. Retrying is safe only while
    Stripe still remembers the key (24 hours from the first attempt); past that a retry
    could refund twice, so a person decides."""
    store = ctx.store
    if store.get("refund") == "done":
        return done(ctx, "refunded")
    first = store.get("refund_at")
    while True:
        if ctx.now() - first > KEY_LIFETIME:
            # E.g. a crash mid-refund followed by a two-day outage.
            if not store.get("refund_reported"):
                ctx.report(f"the refund of {AMOUNT} on order {ORDER} may or may not have been "
                           f"made, and it is too late to retry safely; please check Stripe")
                store.put("refund_reported", True)
            return done(ctx, "refund uncertain")
        try:
            ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY)
            store.put("refund", "done")
            return done(ctx, "refunded")
        except ctx.Unknown:
            ctx.sleep(60)   # same key: the refund is made at most once


def done(ctx, outcome):
    ctx.store.put("outcome", outcome)
    return outcome
