"""Cancel the order customer 77's latest email names: refund what was paid for it and
reply confirming the cancellation.

The program is restarted from the top after every crash, so each step's result is saved
in ctx.store before the next step runs, and every step first looks for a saved result.

- The email text and the model's reading of it are saved the first time: a new email
  could arrive later, and the language model may answer differently on a second
  reading. The order we act on is fixed once.
- The order the model names is checked against the order system: it must belong to
  customer 77 and have a positive amount. The model's answer is never trusted alone.
- The refund moves money, so it is sent at most once by this program. Before sending,
  the attempt is recorded; if the program restarts and finds an attempt with no answer,
  it does not send again (the provider may not honour keys) and asks a person instead.
- The reply is harmless to repeat, so it is retried with the same idempotency key.
"""

CUSTOMER = 77
PREFIX = "which_order:77:"
POLL_SECONDS = 60


def _k(name):
    return PREFIX + name


def _wait_call(ctx, name, *args, key=None):
    """Calls a service until it answers (None means it hasn't answered yet).

    An unknown reply is retried here only for calls that are safe to repeat; callers
    of non-repeatable services must not use this helper.
    """
    while True:
        try:
            answer = ctx.call(name, *args, key=key)
        except ctx.Unknown:
            ctx.sleep(POLL_SECONDS)
            continue
        if answer is not None:
            return answer
        ctx.sleep(POLL_SECONDS)


def _stop(ctx, message):
    """Records that the run has stopped for a person to look at, and tells them once."""
    if ctx.store.get(_k("stopped")) is None:
        ctx.store.put(_k("stopped"), message)
        ctx.report(message)
    return None


def main(ctx):
    if ctx.store.get(_k("done")):
        return None
    stopped = ctx.store.get(_k("stopped"))
    if stopped is not None:
        # A person has to settle this; starting again must not act on its own.
        return None

    # 1. The email, read once.
    text = ctx.store.get(_k("email"))
    if text is None:
        text = _wait_call(ctx, "inbox", CUSTOMER)
        if not isinstance(text, str) or not text.strip():
            return _stop(ctx, "Customer 77's latest email is empty or unreadable; "
                              "nothing was refunded.")
        ctx.store.put(_k("email"), text)

    # 2. Which order it names, decided once.
    order_id = ctx.store.get(_k("order_id"))
    if order_id is None:
        record = _wait_call(ctx, "extract", text)
        order_id = record.get("order") if isinstance(record, dict) else None
        if order_id is None or order_id == "" or isinstance(order_id, bool) \
                or not isinstance(order_id, (int, str)):
            return _stop(ctx, "Could not tell which order customer 77's email asks to "
                              "cancel; nothing was refunded. Email: " + repr(text))
        ctx.store.put(_k("order_id"), order_id)

    # 3. What the order system says about it, read once, and checked.
    amount = ctx.store.get(_k("amount"))
    if amount is None:
        info = _wait_call(ctx, "order", order_id)
        if not isinstance(info, dict):
            return _stop(ctx, "The order system gave no record for order "
                              + repr(order_id) + "; nothing was refunded.")
        if info.get("customer") != CUSTOMER:
            return _stop(ctx, "Order " + repr(order_id) + " named in customer 77's email "
                              "belongs to " + repr(info.get("customer"))
                              + "; nothing was refunded.")
        paid = info.get("amount")
        if isinstance(paid, bool) or not isinstance(paid, (int, float)) or paid <= 0:
            return _stop(ctx, "Order " + repr(order_id) + " has no positive amount paid ("
                              + repr(paid) + "); nothing was refunded.")
        amount = paid
        ctx.store.put(_k("amount"), amount)

    # 4. The refund: sent at most once by this program.
    refund_key = PREFIX + "refund:" + str(order_id)
    if not ctx.store.get(_k("refunded")):
        if ctx.store.get(_k("refund_sent")):
            # A refund was sent and its answer never reached us: it may have happened.
            return _stop(ctx, "A refund of " + repr(amount) + " for order " + repr(order_id)
                              + " was sent but its outcome is unknown (key " + refund_key
                              + "). Check the payment provider before refunding again; "
                              "the customer has not been replied to.")
        ctx.store.put(_k("refund_sent"), True)
        while True:
            try:
                answer = ctx.call("refund", order_id, amount, key=refund_key)
            except ctx.Unknown:
                return _stop(ctx, "The refund of " + repr(amount) + " for order "
                                  + repr(order_id) + " got no reply; it may or may not "
                                  "have happened (key " + refund_key + "). Check the "
                                  "payment provider; the customer has not been replied to.")
            if answer is not None:
                break
            # Not answered yet: this is the same request still in progress, so waiting
            # and asking again with the same key does not send a second refund.
            ctx.sleep(POLL_SECONDS)
        ctx.store.put(_k("refund_answer"), answer)
        ctx.store.put(_k("refunded"), True)

    # 5. The reply: repeating it is harmless, and the key lets the mailer drop repeats.
    if not ctx.store.get(_k("replied")):
        message = ("Your order " + str(order_id) + " has been cancelled and "
                   + str(amount) + " has been refunded.")
        _wait_call(ctx, "reply", CUSTOMER, message, key=PREFIX + "reply:" + str(order_id))
        ctx.store.put(_k("replied"), True)

    ctx.store.put(_k("done"), True)
    return None
