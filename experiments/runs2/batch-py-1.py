# Refund every order in return batch 12, then email each refunded customer.
#
# The program may be restarted from the top at any line, so every step's
# progress is saved in ctx.store under a name that includes the order, and
# every step first checks the store to see whether it was already done.

BATCH = 12
DAY = 86_400
APPROVAL_LIMIT = 500           # orders over this need a manager's approval
APPROVAL_WAIT = 3 * DAY        # no answer within this: skip the order
FRAUD_MAX_AGE = 3_600          # never refund on a fraud check older than this
STRIPE_KEY_LIFE = DAY          # Stripe remembers request keys for 24 hours
POLL = 600


def read(ctx, name, *args):
    """Call a service that changes nothing; a lost reply is simply asked again."""
    while True:
        try:
            return ctx.call(name, *args)
        except ctx.Unknown:
            ctx.sleep(30)


def main(ctx):
    # Keep the batch's list itself, so every run works through the same orders.
    orders = ctx.store.get("orders")
    if orders is None:
        orders = [
            {"order": r["order"], "amount": r["amount"]}
            for r in read(ctx, "returns", BATCH)
        ]
        ctx.store.put("orders", orders)

    for rec in orders:
        handle(ctx, rec["order"], rec["amount"])


def handle(ctx, order, amount):
    status = ctx.store.get(f"status-{order}")
    if status in ("skipped", "emailed", "email-unsure"):
        return

    if status != "refunded":
        if amount > APPROVAL_LIMIT and not approved(ctx, order):
            ctx.store.put(f"status-{order}", "skipped")
            return
        if not refund(ctx, order, amount):
            ctx.store.put(f"status-{order}", "skipped")
            return
        ctx.store.put(f"status-{order}", "refunded")

    email(ctx, order)


def approved(ctx, order):
    """True if the manager approved; False if declined or no answer within 3 days."""
    saved = ctx.store.get(f"decision-{order}")
    if saved is not None:
        return saved

    # Asking puts a request in a queue that can't recognise a repeat: ask once.
    ask = ctx.store.get(f"ask-{order}")
    if ask is None:
        ctx.store.put(f"ask-{order}", "sending")
        # The clock starts before the request goes, and survives restarts.
        ctx.store.put(f"asked_at-{order}", ctx.now())
        try:
            ctx.call("ask_manager", order)
            ctx.store.put(f"ask-{order}", "sent")
        except ctx.Unknown:
            ctx.store.put(f"ask-{order}", "unknown")
            ctx.report(f"the approval request for order {order} may not have "
                       f"reached the managers' queue; it will be skipped if no "
                       f"answer comes within 3 days")
    elif ask != "sent" and not ctx.store.get(f"ask-reported-{order}"):
        ctx.report(f"the approval request for order {order} may not have "
                   f"reached the managers' queue; it will be skipped if no "
                   f"answer comes within 3 days")
        ctx.store.put(f"ask-reported-{order}", True)

    asked_at = ctx.store.get(f"asked_at-{order}")
    while True:
        # Ask for the answer before checking the clock: after a long outage,
        # an answer given in time is still honoured.
        answer = read(ctx, "decision", order)
        if answer is not None:
            ctx.store.put(f"decision-{order}", bool(answer))
            return bool(answer)
        if ctx.now() - asked_at > APPROVAL_WAIT:
            ctx.store.put(f"decision-{order}", False)
            return False
        ctx.sleep(POLL)


def fresh_fraud_check(ctx, order):
    """True if the order looks fraudulent, from a check at most an hour old."""
    checked_at = ctx.store.get(f"fraud_at-{order}")
    if checked_at is None or ctx.now() - checked_at > FRAUD_MAX_AGE:
        fraudulent = read(ctx, "fraud_check", order)
        ctx.store.put(f"fraud-{order}", bool(fraudulent))
        ctx.store.put(f"fraud_at-{order}", ctx.now())
    return ctx.store.get(f"fraud-{order}")


def refund(ctx, order, amount):
    """Refund the order once. False if it was skipped as fraudulent."""
    key = f"refund-batch{BATCH}-order{order}"
    first_try = ctx.store.get(f"refund_first-{order}")

    while True:
        # A refund attempt is never sent on a fraud check more than an hour old,
        # including a repeat of an attempt whose reply was lost.
        if fresh_fraud_check(ctx, order):
            if first_try is not None:
                ctx.report(f"order {order} now looks fraudulent, but an earlier "
                           f"refund attempt (key {key}) may have gone through")
            return False

        if first_try is not None and ctx.now() - first_try > STRIPE_KEY_LIFE:
            # Stripe has forgotten the key: a retry could refund twice.
            ctx.report(f"the refund of {amount} for order {order} may or may not "
                       f"have gone through (key {key}); a person must check Stripe")
            # Mark refunded-unsure so it is not retried; no email without knowing.
            ctx.store.put(f"status-{order}", "skipped")
            return False

        if first_try is None:
            first_try = ctx.now()
            ctx.store.put(f"refund_first-{order}", first_try)

        try:
            ctx.call("refund", order, amount, key=key)
            return True
        except ctx.Unknown:
            ctx.sleep(60)   # retry with the same key: done at most once


def email(ctx, order):
    """Email the customer once; an email can't recognise a repeat."""
    state = ctx.store.get(f"email-{order}")
    if state is None:
        ctx.store.put(f"email-{order}", "sending")
        try:
            ctx.call("email", order, f"Your refund for order {order} is on its way.")
            ctx.store.put(f"email-{order}", "sent")
            ctx.store.put(f"status-{order}", "emailed")
        except ctx.Unknown:
            ctx.store.put(f"email-{order}", "unknown")
            ctx.store.put(f"status-{order}", "email-unsure")
            ctx.report(f"the refund email for order {order} may not have gone")
    elif state != "sent":
        ctx.store.put(f"status-{order}", "email-unsure")
        ctx.report(f"the refund email for order {order} may not have gone")
    else:
        ctx.store.put(f"status-{order}", "emailed")
