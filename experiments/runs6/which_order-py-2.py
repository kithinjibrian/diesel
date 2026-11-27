"""Cancel the order customer 77's email names: refund what was paid for it, then
reply confirming the cancellation.

The program can be restarted from the top at any moment, so every answer that
decides what happens next (the email text, the order the model read from it,
the order record) is saved in the store the first time it is known, and every
later run uses the saved answer. Otherwise a new email arriving, or the model
reading the same email differently, could make a restart refund a different
order than the first run did.

The refund and the reply change the world, so each is sent with an idempotency
key fixed by the customer and the order: a repeat after a crash or an unknown
reply is recognised by the service as the same request.
"""

CUSTOMER = 77
POLL_SECONDS = 60


def ask(ctx, name, *args, key=None):
    """Calls a service until it answers. None means it hasn't answered yet;
    an unknown reply is asked again (with the same key, if any)."""
    while True:
        try:
            answer = ctx.call(name, *args, key=key)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            return answer
        ctx.sleep(POLL_SECONDS)


def remembered(ctx, store_key, compute):
    """The value saved under store_key, or compute() saved there first."""
    value = ctx.store.get(store_key)
    if value is None:
        value = compute()
        ctx.store.put(store_key, value)
    return value


def stop(ctx, why):
    """Records that the program gave up, tells a person, and ends."""
    if ctx.store.get("stopped") is None:
        ctx.store.put("stopped", why)
        ctx.report(why)


def main(ctx):
    if ctx.store.get("done"):
        return
    if ctx.store.get("stopped") is not None:
        return

    # The email is read once: a later email must not change which order a
    # restarted run cancels.
    text = remembered(ctx, "email", lambda: ask(ctx, "inbox", CUSTOMER))

    # The model is asked once: asked again, it might name another order.
    extracted = remembered(ctx, "extracted", lambda: ask(ctx, "extract", text))
    order_no = extracted.get("order") if isinstance(extracted, dict) else None
    if order_no is None or order_no == "":
        stop(ctx, f"Customer {CUSTOMER}'s email names no order to cancel: {text!r}")
        return

    record = remembered(ctx, "order", lambda: ask(ctx, "order", order_no))

    # The model's reading is not trusted to name the customer's own order.
    if record.get("customer") != CUSTOMER:
        stop(
            ctx,
            f"Order {order_no} from customer {CUSTOMER}'s email belongs to "
            f"customer {record.get('customer')!r}; nothing was refunded.",
        )
        return

    amount = record.get("amount")
    if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
        stop(
            ctx,
            f"Order {order_no} has no refundable amount ({amount!r}); "
            "nothing was refunded.",
        )
        return

    if not ctx.store.get("refunded"):
        ask(ctx, "refund", order_no, amount, key=f"refund-{CUSTOMER}-{order_no}")
        ctx.store.put("refunded", True)

    if not ctx.store.get("replied"):
        ask(
            ctx,
            "reply",
            CUSTOMER,
            f"Your order {order_no} has been cancelled, and the {amount} you "
            "paid for it has been refunded.",
            key=f"reply-{CUSTOMER}-{order_no}",
        )
        ctx.store.put("replied", True)

    ctx.store.put("done", True)
