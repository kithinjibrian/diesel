"""Credits for late deliveries.

Every late order of customer 77 earns a credit of 10. Each late order is
credited once, then the customer gets one text with the total. If no order
was late, nothing is sent.

Restart-safety:
- The list of late orders is taken once and saved, so a restart (or an
  order history that changes meanwhile) can't change which orders are
  credited or the total the text announces.
- Each credit carries a request id naming the order, so the ledger does it
  at most once however many times it is sent; progress per order is saved.
- The text can't recognise a repeat: it is marked "sending" before it goes
  and "sent" after, and is never sent again if a restart finds it unsure.
"""

CUSTOMER = 77
CREDIT_AMOUNT = 10
MAX_ATTEMPTS = 5


def _late_orders(ctx):
    """The late orders to credit, decided once and kept in the store."""
    late = ctx.store.get("late_orders")
    if late is None:
        # Looking up the history changes nothing, so it can be repeated freely.
        orders = ctx.call("history", CUSTOMER)
        late = []
        for record in orders or []:
            if record.get("late") is True and record.get("order") is not None:
                if record["order"] not in late:
                    late.append(record["order"])
        ctx.store.put("late_orders", late)
    return late


def _credit(ctx, order):
    """Credits one order exactly once, using a request id that names it."""
    done_key = f"credited-{CUSTOMER}-{order}"
    if ctx.store.get(done_key):
        return
    request_id = f"late-credit-{CUSTOMER}-{order}"
    for attempt in range(MAX_ATTEMPTS):
        try:
            ctx.call("credit", CUSTOMER, order, CREDIT_AMOUNT, key=request_id)
            break
        except ctx.Unknown:
            # Same request id on every attempt: the ledger ignores a repeat.
            if attempt == MAX_ATTEMPTS - 1:
                raise
            ctx.sleep(30)
    ctx.store.put(done_key, True)


def _send_total(ctx, total):
    """Sends the one text with the total; never twice."""
    reason = (
        f"the late-delivery credit text to customer {CUSTOMER} "
        f"(total {total}) may not have gone; check before sending it again"
    )
    state = ctx.store.get("sms")
    if state is None:
        ctx.store.put("sms", "sending")
        try:
            ctx.call(
                "sms",
                CUSTOMER,
                f"We're sorry some of your orders arrived late. "
                f"We've credited your account with {total} in total.",
            )
            ctx.store.put("sms", "sent")
        except ctx.Unknown:
            ctx.store.put("sms", "unknown")
            ctx.report(reason)
    elif state == "sending":
        # A crash after marking it but before knowing: it may have gone.
        ctx.store.put("sms", "unknown")
        ctx.report(reason)
    # "sent" or "unknown" (already reported): nothing more to do.


def main(ctx):
    late = _late_orders(ctx)
    if not late:
        return

    for order in late:
        _credit(ctx, order)

    total = CREDIT_AMOUNT * len(late)
    _send_total(ctx, total)
