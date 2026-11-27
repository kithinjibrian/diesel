"""Credits for late deliveries, for customer 77.

Every late order in the customer's history earns a credit of 10. Each credit is
sent to the ledger with a request id naming that order, so a repeat is ignored.
When every late order is credited, the customer gets one text message with the
total; if no order was late, nothing is sent.

The program can be started again at any line: progress lives in ctx.store.
"""

CUSTOMER = 77
CREDIT = 10

# A request id is trusted to be recognised for a while only; a retry of a
# credit first tried longer ago than this goes to a person instead.
KEY_WINDOW = 20 * 3_600


def credit_key(order):
    return f"late-credit-{CUSTOMER}-{order}"


def late_orders(ctx):
    """The late orders, fixed once so a restart works on the same list."""
    late = ctx.store.get("late_orders")
    if late is None:
        orders = ctx.call("history", CUSTOMER)   # changes nothing: safe to repeat
        late = [o["order"] for o in orders if o.get("late")]
        ctx.store.put("late_orders", late)
    return late


def credit_order(ctx, order):
    """Credit one late order. True when it is known to be done."""
    state = ctx.store.get(f"credit-{order}")
    if state == "done":
        return True
    if state == "held":
        return False

    started = ctx.store.get(f"credit-started-{order}")
    if started is None:
        started = ctx.now()
        ctx.store.put(f"credit-started-{order}", started)
    elif ctx.now() - started > KEY_WINDOW:
        # An earlier attempt may or may not have landed, and the ledger may
        # no longer remember its request id: retrying could credit twice.
        ctx.store.put(f"credit-{order}", "held")
        ctx.report(
            f"the late-delivery credit of {CREDIT} for customer {CUSTOMER}, "
            f"order {order}, was first tried long ago and may or may not have "
            f"been applied: please check the ledger"
        )
        return False

    for _ in range(3):
        try:
            ctx.call("credit", CUSTOMER, order, CREDIT, key=credit_key(order))
            ctx.store.put(f"credit-{order}", "done")
            return True
        except ctx.Unknown:
            ctx.sleep(30)   # same key next time: applied at most once
    # Still no answer: crash and start again; the start time is kept.
    raise ctx.Unknown(f"credit for order {order} got no answer")


def send_total(ctx, total):
    """The one text message, never sent twice."""
    state = ctx.store.get("sms")
    text = f"You have been credited {total} in total for late deliveries."
    if state is None:
        ctx.store.put("sms", "sending")
        try:
            ctx.call("sms", CUSTOMER, text)
            ctx.store.put("sms", "sent")
        except ctx.Unknown:
            ctx.store.put("sms", "unknown")
            ctx.report(
                f"the late-delivery credit text to customer {CUSTOMER} "
                f"(total {total}) may not have gone"
            )
    elif state == "sending":
        # A crash came between deciding to send and knowing it went.
        ctx.store.put("sms", "unknown")
        ctx.report(
            f"the late-delivery credit text to customer {CUSTOMER} "
            f"(total {total}) may not have gone"
        )


def main(ctx):
    late = late_orders(ctx)
    if not late:
        return

    all_done = True
    for order in late:
        if not credit_order(ctx, order):
            all_done = False

    if not all_done:
        # The total isn't known for sure; a person was told which credit to check.
        return

    send_total(ctx, CREDIT * len(late))
