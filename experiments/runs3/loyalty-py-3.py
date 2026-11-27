"""Credits for late deliveries: customer 77 earns 10 for each late order,
then gets one text message with the total (none if nothing was late).

Written to be restarted at any line: every step's progress lives in
ctx.store, credits carry an idempotency key naming the order, and the
text message is never sent twice.
"""

CUSTOMER = 77
CREDIT_PER_LATE_ORDER = 10


def credit_key(order):
    # Names the real-world action: one credit for this customer's order.
    return f"late-credit-{CUSTOMER}-{order}"


def late_orders(ctx):
    """The late orders, fixed at the first look so a restart credits and
    totals the same set even if the history changes meanwhile."""
    saved = ctx.store.get("late_orders")
    if saved is not None:
        return saved
    history = ctx.call("history", CUSTOMER)  # reads only: safe to repeat
    late = []
    for record in history:
        if record.get("late") is True:
            order = record.get("order")
            if order not in late:
                late.append(order)
    ctx.store.put("late_orders", late)
    return late


def credit_order(ctx, order):
    done_name = f"credited-{order}"
    if ctx.store.get(done_name):
        return
    key = credit_key(order)
    try:
        ctx.call("credit", CUSTOMER, order, CREDIT_PER_LATE_ORDER, key=key)
    except ctx.Unknown:
        # Same key: the ledger ignores a request id it has seen, so this
        # credits at most once. If it is unknown again, the crash restarts
        # the program, which retries with the same key.
        ctx.call("credit", CUSTOMER, order, CREDIT_PER_LATE_ORDER, key=key)
    ctx.store.put(done_name, True)


def send_total(ctx, total):
    state = ctx.store.get("sms")
    if state == "sent":
        return
    if state is not None:
        # It was about to go, or its reply never came: it may have gone.
        # A text can't be recognised as a repeat, so a person decides.
        ctx.report(
            f"the text telling customer {CUSTOMER} of their {total} credit "
            "may not have gone; check before sending it again"
        )
        return
    ctx.store.put("sms", "sending")
    try:
        ctx.call(
            "sms",
            CUSTOMER,
            f"Some of your orders arrived late, so we have credited your "
            f"account with {total} in total. Sorry for the delay.",
        )
        ctx.store.put("sms", "sent")
    except ctx.Unknown:
        ctx.store.put("sms", "unknown")
        ctx.report(
            f"the text telling customer {CUSTOMER} of their {total} credit "
            "may not have gone; check before sending it again"
        )


def main(ctx):
    late = late_orders(ctx)
    if not late:
        return  # nothing was late: send nothing

    for order in late:
        credit_order(ctx, order)

    total = CREDIT_PER_LATE_ORDER * len(late)
    send_total(ctx, total)
