"""Credits for late deliveries, for customer 77.

Every late order in the customer's history earns a credit of 10. Once all are
credited, the customer gets one text message with the total. If no order was
late, nothing is sent.

The program can be started again from the top at any line, so all progress is
kept in ctx.store:

- "late_orders": the late orders, fixed the first time the history is read, so
  a restart credits the same set and the total in the text matches.
- "credit-{order}": "sent_at:<time>" while a credit request may be in flight,
  "done" once the ledger answered.
- "sms": "sending" before the text goes, "sent" after, "unknown" if the reply
  never came.
"""

CUSTOMER = 77
CREDIT = 10

# How long the ledger can be trusted to recognise a repeated request id. After a
# longer gap (an outage), a retry might be taken as new, so a person decides.
KEY_WINDOW = 24 * 3_600

# How many times to resend one credit after an unknown reply, in one run.
RETRIES = 5


def credit_key(order):
    # Names the real-world action: this customer's credit for this order.
    return f"credit-{CUSTOMER}-{order}"


def late_orders(ctx):
    saved = ctx.store.get("late_orders")
    if saved is not None:
        return saved
    # history changes nothing, so reading it again after a crash is harmless.
    orders = ctx.call("history", CUSTOMER)
    late = []
    for record in orders:
        order = record.get("order")
        if record.get("late") is True and order is not None and order not in late:
            late.append(order)
    ctx.store.put("late_orders", late)
    return late


def credit_order(ctx, order):
    """Credits one order. True once it is done; False if a person must decide."""
    name = f"credit-{order}"
    state = ctx.store.get(name)
    if state == "done":
        return True
    if state is not None:
        # A request went before a crash. Retrying with the same id is safe only
        # while the ledger still remembers it.
        sent_at = int(state.split(":", 1)[1])
        if ctx.now() - sent_at > KEY_WINDOW:
            ctx.report(
                f"the credit of {CREDIT} for customer {CUSTOMER}, order {order}, "
                f"may or may not have been made (request {credit_key(order)} "
                f"sent too long ago to retry safely); please check the ledger"
            )
            return False
    else:
        ctx.store.put(name, f"sent_at:{ctx.now()}")

    for _ in range(RETRIES):
        try:
            ctx.call("credit", CUSTOMER, order, CREDIT, key=credit_key(order))
            ctx.store.put(name, "done")
            return True
        except ctx.Unknown:
            # Same id on every attempt: the ledger does it at most once.
            ctx.sleep(60)
    ctx.report(
        f"the credit of {CREDIT} for customer {CUSTOMER}, order {order}, got no "
        f"answer after {RETRIES} attempts (request {credit_key(order)}); "
        f"please check the ledger"
    )
    return False


def send_text(ctx, total):
    text = f"You have been credited {total} for late deliveries."
    state = ctx.store.get("sms")
    if state is None:
        ctx.store.put("sms", "sending")
        try:
            ctx.call("sms", CUSTOMER, text)
            ctx.store.put("sms", "sent")
        except ctx.Unknown:
            ctx.store.put("sms", "unknown")
            ctx.report(
                f"the text to customer {CUSTOMER} about a credit of {total} "
                f"may not have gone; it will not be sent again"
            )
    elif state != "sent":
        # It may have gone: an SMS can't recognise a repeat, so never resend.
        ctx.report(
            f"the text to customer {CUSTOMER} about a credit of {total} "
            f"may not have gone; it will not be sent again"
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
        # The total isn't certain, so the text would be wrong: a person decides.
        ctx.report(
            f"the text to customer {CUSTOMER} about late-delivery credits was "
            f"not sent because some credits are unconfirmed"
        )
        return

    send_text(ctx, CREDIT * len(late))
