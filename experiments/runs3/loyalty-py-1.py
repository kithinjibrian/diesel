"""Credits for late deliveries: customer 77 earns 10 per late order, then one text with the total."""

CUSTOMER = 77
CREDIT = 10
# The ledger remembers request ids for a while; a retry after this gap could be a new request.
KEY_WINDOW = 20 * 3_600


def credit_order(ctx, order):
    """Credits one order once. Returns True when done, False when a person must check it."""
    name = f"credit-{CUSTOMER}-{order}"
    state = ctx.store.get(name)
    if state == "done":
        return True
    if state == "held":
        return False
    started = ctx.store.get(f"{name}-at")
    if started is None:
        started = ctx.now()
        ctx.store.put(f"{name}-at", started)
    while True:
        if ctx.now() - started > KEY_WINDOW:
            # An earlier attempt may have gone through and the ledger may have forgotten its id.
            ctx.store.put(name, "held")
            ctx.report(
                f"the credit of {CREDIT} for order {order} of customer {CUSTOMER} may or may not "
                f"have been made; check the ledger before crediting it"
            )
            return False
        try:
            ctx.call("credit", CUSTOMER, order, CREDIT, key=name)
            ctx.store.put(name, "done")
            return True
        except ctx.Unknown:
            ctx.sleep(30)


def main(ctx):
    # Take the late orders once and keep them, so a restart credits and totals the same orders.
    late = ctx.store.get("late_orders")
    if late is None:
        orders = ctx.call("history", CUSTOMER)
        late = [o["order"] for o in orders if o.get("late")]
        ctx.store.put("late_orders", late)

    if not late:
        return

    credited = 0
    held = []
    for order in late:
        if credit_order(ctx, order):
            credited += CREDIT
        else:
            held.append(order)

    if held:
        # The total isn't known for sure; a person decides what to tell the customer.
        if not ctx.store.get("sms_held_reported"):
            ctx.store.put("sms_held_reported", True)
            ctx.report(
                f"no text sent to customer {CUSTOMER}: credits for orders {held} are uncertain"
            )
        return

    text = f"You have been credited {credited} for late deliveries."
    state = ctx.store.get("sms")
    if state is None:
        ctx.store.put("sms", "sending")
        try:
            ctx.call("sms", CUSTOMER, text)
            ctx.store.put("sms", "sent")
        except ctx.Unknown:
            ctx.store.put("sms", "unknown")
            ctx.report(f"the credit text to customer {CUSTOMER} may not have gone")
    elif state != "sent":
        if not ctx.store.get("sms_reported"):
            ctx.store.put("sms_reported", True)
            ctx.report(f"the credit text to customer {CUSTOMER} may not have gone")
