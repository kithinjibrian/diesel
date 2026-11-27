BATCH = 12
HOUR = 3_600
DAY = 86_400
APPROVAL_LIMIT = 500
APPROVAL_WAIT = 3 * DAY
FRAUD_MAX_AGE = HOUR
# Stripe remembers keys for 24 hours. Leave a margin so a retry is never
# sent just as the key is forgotten.
KEY_WINDOW = 23 * HOUR


def read(ctx, name, *args):
    """Call a service that changes nothing. A repeat is harmless, so retry until it answers."""
    while True:
        try:
            return ctx.call(name, *args)
        except ctx.Unknown:
            ctx.sleep(60)


def orders(ctx):
    """The batch's orders, saved once so every restart works on the same list and amounts."""
    saved = ctx.store.get("orders")
    if saved is None:
        saved = [{"order": r["order"], "amount": r["amount"]} for r in read(ctx, "returns", BATCH)]
        ctx.store.put("orders", saved)
    return saved


def fraud_ok(ctx, order):
    """True if a fraud check no more than an hour old says the order is clean."""
    checked_at = ctx.store.get(f"fraud-at-{order}")
    if checked_at is None or ctx.now() - checked_at > FRAUD_MAX_AGE:
        fraudulent = read(ctx, "fraud_check", order)
        ctx.store.put(f"fraud-{order}", fraudulent)
        ctx.store.put(f"fraud-at-{order}", ctx.now())
    return not ctx.store.get(f"fraud-{order}")


def approved(ctx, order):
    """Ask the manager once, then wait for an answer. The deadline is kept in the store."""
    asked = ctx.store.get(f"ask-{order}")
    if asked is None:
        # Start the clock before sending, so a crash can't restart it.
        ctx.store.put(f"asked-at-{order}", ctx.now())
        ctx.store.put(f"ask-{order}", "sending")
        try:
            ctx.call("ask_manager", order)
            ctx.store.put(f"ask-{order}", "sent")
        except ctx.Unknown:
            ctx.store.put(f"ask-{order}", "unknown")
            ctx.report(f"the approval request for order {order} may not have reached the managers")
    elif asked != "sent" and not ctx.store.get(f"ask-reported-{order}"):
        # It was about to go out when the program stopped: don't send it twice.
        ctx.store.put(f"ask-reported-{order}", True)
        ctx.report(f"the approval request for order {order} may not have reached the managers")

    asked_at = ctx.store.get(f"asked-at-{order}")
    while True:
        # Look for an answer before checking the deadline: after a long outage
        # the manager may have decided while the program was down.
        answer = read(ctx, "decision", order)
        if answer is not None:
            return bool(answer)
        if ctx.now() - asked_at > APPROVAL_WAIT:
            return False
        ctx.sleep(600)


def refunded(ctx, order, amount):
    """Refund once, with a key naming this refund. Returns True once it is known to be done."""
    key = f"refund-batch{BATCH}-{order}"
    state = ctx.store.get(f"refund-{order}")
    if state == "done":
        return True
    if state == "unknown":
        return False  # already reported; a person decides

    first_sent = ctx.store.get(f"refund-at-{order}")
    if first_sent is not None and ctx.now() - first_sent > KEY_WINDOW:
        # Stripe may have forgotten the key: a retry could pay twice.
        ctx.store.put(f"refund-{order}", "unknown")
        ctx.report(f"refund of {amount} for order {order} may or may not have gone through; "
                   f"too long ago to retry safely, please check Stripe")
        return False

    for _ in range(5):
        # Every attempt, the first or a retry, needs a fresh fraud check.
        if not fraud_ok(ctx, order):
            if first_sent is not None:
                ctx.store.put(f"refund-{order}", "unknown")
                ctx.report(f"order {order} now looks fraudulent, but a refund of {amount} "
                           f"may already have been sent; please check Stripe")
            else:
                ctx.store.put(f"refund-{order}", "skipped")
            return False
        if first_sent is None:
            first_sent = ctx.now()
            ctx.store.put(f"refund-at-{order}", first_sent)
        ctx.store.put(f"refund-{order}", "sending")
        try:
            ctx.call("refund", order, amount, key=key)
            ctx.store.put(f"refund-{order}", "done")
            return True
        except ctx.Unknown:
            if ctx.now() - first_sent > KEY_WINDOW:
                break
            ctx.sleep(60)

    ctx.store.put(f"refund-{order}", "unknown")
    ctx.report(f"refund of {amount} for order {order} got no reply; please check Stripe")
    return False


def email_once(ctx, order):
    """An email can't be recognised as a repeat: send it at most once."""
    state = ctx.store.get(f"email-{order}")
    if state == "sent" or state == "reported":
        return
    if state is None:
        ctx.store.put(f"email-{order}", "sending")
        try:
            ctx.call("email", order, "Your refund is on its way.")
            ctx.store.put(f"email-{order}", "sent")
            return
        except ctx.Unknown:
            pass
    # It was sending when the program stopped, or the reply never came.
    ctx.store.put(f"email-{order}", "reported")
    ctx.report(f"the refund email for order {order} may not have gone")


def main(ctx):
    for item in orders(ctx):
        order, amount = item["order"], item["amount"]
        status = ctx.store.get(f"status-{order}")
        if status in ("done", "skipped", "needs-person"):
            continue

        if status is None:
            # Check for fraud first so a manager isn't asked about a fraudulent order.
            if not fraud_ok(ctx, order):
                ctx.store.put(f"status-{order}", "skipped")
                continue
            ctx.store.put(f"status-{order}", "checking")

        if amount > APPROVAL_LIMIT and ctx.store.get(f"refund-{order}") is None:
            ok = ctx.store.get(f"approved-{order}")
            if ok is None:
                ok = approved(ctx, order)
                ctx.store.put(f"approved-{order}", ok)
            if not ok:
                ctx.store.put(f"status-{order}", "skipped")
                continue

        if refunded(ctx, order, amount):
            email_once(ctx, order)
            ctx.store.put(f"status-{order}", "done")
        elif ctx.store.get(f"refund-{order}") == "skipped":
            ctx.store.put(f"status-{order}", "skipped")
        else:
            ctx.store.put(f"status-{order}", "needs-person")
