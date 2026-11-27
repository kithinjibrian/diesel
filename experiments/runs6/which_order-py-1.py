"""Cancel the order customer 77's latest email names: refund what was paid, reply.

The program can crash anywhere and restarts from the top, so every answer that
decides what happens next (the email, what the model read in it, the order
record) is saved in the store the first time it arrives and read back after a
crash. The email and the model's reading must not be fetched again after a
restart: a newer email, or a different reading of the same one, could point at
a different order than the one already being refunded.
"""

CUSTOMER = 77
POLL_SECONDS = 60


def ask(ctx, name, *args):
    """Calls a service with no side effects until it gives an answer.

    None means the service hasn't answered yet; an unknown reply is safe to
    send again because reading changes nothing.
    """
    while True:
        try:
            answer = ctx.call(name, *args)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            return answer
        ctx.sleep(POLL_SECONDS)


def remembered(ctx, key, fetch):
    """The value saved under `key`, or fetch it once and save it."""
    value = ctx.store.get(key)
    if value is None:
        value = fetch()
        ctx.store.put(key, value)
    return value


def act(ctx, step, name, *args):
    """Does a side effect once, under an idempotency key that survives crashes.

    Returns True once the service has confirmed it. An unknown reply means the
    service may or may not have done it; the program does not guess. It
    reports, records that the step is in doubt, and stops, so a person decides.
    """
    state = ctx.store.get(step + ":state")
    if state == "done":
        return True
    if state == "unknown":
        return False
    key = "customer-%d:%s" % (CUSTOMER, step)
    while True:
        try:
            answer = ctx.call(name, *args, key=key)
        except ctx.Unknown:
            ctx.store.put(step + ":state", "unknown")
            ctx.report(
                "%s for customer %d (args %r, key %s) got no reply: it may or "
                "may not have been done. Check before doing it by hand."
                % (name, CUSTOMER, list(args), key)
            )
            return False
        if answer is not None:
            ctx.store.put(step + ":answer", answer)
            ctx.store.put(step + ":state", "done")
            return True
        # Not answered yet: the same key makes asking again a repeat, not a
        # second request.
        ctx.sleep(POLL_SECONDS)


def stop(ctx, reason):
    """Reports once why the program won't act, and remembers it did."""
    if ctx.store.get("stopped") is None:
        ctx.store.put("stopped", reason)
        ctx.report("Not cancelling for customer %d: %s" % (CUSTOMER, reason))


def main(ctx):
    if ctx.store.get("finished") or ctx.store.get("stopped") is not None:
        return

    text = remembered(ctx, "email", lambda: ask(ctx, "inbox", CUSTOMER))
    asked = remembered(ctx, "extracted", lambda: ask(ctx, "extract", text))

    order_id = asked.get("order") if isinstance(asked, dict) else None
    if order_id is None or order_id == "":
        stop(ctx, "the model found no order number in the email: %r" % (text,))
        return

    record = remembered(ctx, "order", lambda: ask(ctx, "order", order_id))

    # The model only read an email; the order system says whose order it is
    # and what was paid. Never refund an order the customer didn't place.
    if not isinstance(record, dict) or record.get("customer") != CUSTOMER:
        stop(
            ctx,
            "order %r, named in the email, belongs to %r, not this customer"
            % (order_id, record.get("customer") if isinstance(record, dict) else None),
        )
        return
    amount = record.get("amount")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
        stop(ctx, "order %r has no amount to refund: %r" % (order_id, amount))
        return

    if not act(ctx, "refund", "refund", order_id, amount):
        return

    message = (
        "Your order %s has been cancelled, and %s has been refunded to you."
        % (order_id, amount)
    )
    if not act(ctx, "reply", "reply", CUSTOMER, message):
        return

    ctx.store.put("finished", True)
