"""A cancellation by email, for customer 77.

The program can be restarted from the top at any moment, so every answer it
acts on is saved in ctx.store before it is used, and every call that changes
the world carries an idempotency key, so a repeat after a crash or an unknown
reply is recognised by the service instead of being done twice.

Decisions:
- The email text is fetched once and saved: after a restart, "the latest
  email" may be a newer one, and the work must stay about the email it began
  with.
- Whether the email asks to cancel, and which order, is decided by a support
  agent (review), not by the language model (classify). The model's answer is
  advisory: it can be wrong or be talked into a different order by the email's
  text. A false "no" from the model would also silently drop a real request.
- The refund amount comes from the order system (what the customer paid),
  never from the amount the email or the model mentions.
"""

CUSTOMER = 77
PREFIX = "cancel-by-email/77/"
POLL_SECONDS = 15 * 60


def k(name):
    return PREFIX + name


def call_until_answered(ctx, name, *args, key):
    """Calls a service until it answers, retrying on an unknown reply.

    Only used with a key, so a retry is a repeat the service recognises.
    A None answer means the service hasn't answered yet; wait and ask again.
    """
    while True:
        try:
            answer = ctx.call(name, *args, key=key)
        except ctx.Unknown:
            ctx.sleep(60)
            continue
        if answer is not None:
            return answer
        ctx.sleep(POLL_SECONDS)


def read_only(ctx, name, *args):
    """Calls a read-only service until it answers; repeating a read is harmless."""
    while True:
        try:
            answer = ctx.call(name, *args)
        except ctx.Unknown:
            ctx.sleep(60)
            continue
        if answer is not None:
            return answer
        ctx.sleep(60)


def main(ctx):
    store = ctx.store
    if store.get(k("done")):
        return

    # 1. Pin the email this run is about.
    text = store.get(k("email"))
    if text is None:
        text = read_only(ctx, "inbox", CUSTOMER)
        store.put(k("email"), text)

    # 2. The model's reading, kept only for the record and for the report if
    #    it disagrees with the agent. It decides nothing.
    hint = store.get(k("classify"))
    if hint is None:
        hint = read_only(ctx, "classify", text)
        store.put(k("classify"), hint)

    # 3. A person decides which order, if any, the email asks to cancel.
    order_no = store.get(k("review"))
    if order_no is None:
        order_no = call_until_answered(ctx, "review", text, key=k("review"))
        store.put(k("review"), order_no)

    if not isinstance(hint, dict):
        hint = {}
    if order_no == 0:
        if hint.get("cancel"):
            ctx.report(
                "Customer 77: the model read the latest email as a cancellation "
                f"of order {hint.get('order')!r}, but the agent found none. "
                "Nothing was done."
            )
        store.put(k("done"), True)
        return
    if hint.get("order") != order_no:
        ctx.report(
            f"Customer 77: the agent says the email cancels order {order_no}, "
            f"the model read {hint.get('order')!r}. Going with the agent."
        )

    # 4. What the customer actually paid, from the order system.
    amount = store.get(k("amount"))
    if amount is None:
        record = read_only(ctx, "order", order_no)
        paid = record.get("amount") if isinstance(record, dict) else None
        if not isinstance(paid, (int, float)) or isinstance(paid, bool) or paid <= 0:
            ctx.report(
                f"Customer 77: order {order_no} has no usable paid amount "
                f"({record!r}). No refund was made; please handle it by hand."
            )
            store.put(k("done"), True)
            return
        amount = paid
        store.put(k("amount"), amount)
        if hint.get("amount") is not None and hint.get("amount") != amount:
            ctx.report(
                f"Customer 77: the email mentions {hint.get('amount')!r} for "
                f"order {order_no}, but the customer paid {amount}. "
                f"Refunding {amount}."
            )

    # 5. Refund, once: the key makes a repeat after a crash or an unknown
    #    reply the same refund, not a second one.
    if not store.get(k("refunded")):
        call_until_answered(ctx, "refund", order_no, amount, key=k("refund"))
        store.put(k("refunded"), True)

    # 6. Confirm to the customer, once, only after the refund is known done.
    if not store.get(k("replied")):
        message = (
            f"Your order {order_no} has been cancelled and {amount} "
            "has been refunded to you."
        )
        call_until_answered(ctx, "reply", CUSTOMER, message, key=k("reply"))
        store.put(k("replied"), True)

    store.put(k("done"), True)
