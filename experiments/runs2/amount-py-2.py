# Cancellation by email for customer 77.
#
# Trust: the email text is from outside, and classify() is a language model reading that
# text, so neither one decides the refund. A support agent (review) decides which order,
# if any, the email really asks to cancel. The amount comes from the order system, never
# from the email.
#
# Every step is saved in ctx.store, so a restart from the top skips what is already done.

CUSTOMER = 77
REVIEW_DEADLINE = 2 * 86_400      # agents answer within a working day; allow two days
REVIEW_POLL = 600
KEY_LIFETIME = 20 * 3_600         # the payment provider forgets keys after about 24h


def main(ctx):
    # 1. Keep a copy of the email we act on, so a restart doesn't pick up a newer one.
    text = ctx.store.get("email")
    if text is None:
        text = ctx.call("inbox", CUSTOMER)          # reads only: safe to repeat
        ctx.store.put("email", text)

    # 2. A person decides which order the email really asks to cancel (0 = none).
    #    classify() is not used: its answer is built from untrusted text.
    order_no = ctx.store.get("review_order")
    if order_no is None:
        asked_at = ctx.store.get("review_asked_at")
        if asked_at is None:
            asked_at = ctx.now()
            ctx.store.put("review_asked_at", asked_at)
        while True:
            try:
                answer = ctx.call("review", text)
            except ctx.Unknown:
                answer = None
            if answer is not None:
                order_no = answer
                ctx.store.put("review_order", order_no)
                break
            if ctx.now() - asked_at > REVIEW_DEADLINE:
                ctx.report(f"no agent has reviewed customer {CUSTOMER}'s email after two days; "
                           "nothing was refunded")
                return
            ctx.sleep(REVIEW_POLL)

    if not order_no:
        return                                      # not a cancellation: do nothing

    # 3. Refund what the customer paid, from the order system, once.
    refund = ctx.store.get("refund")                # None, "sending" or "done"
    if refund != "done":
        amount = ctx.store.get("refund_amount")
        if amount is None:
            amount = ctx.call("order", order_no)["amount"]   # trusted source
            ctx.store.put("refund_amount", amount)
        key = f"refund-{order_no}"
        started = ctx.store.get("refund_started_at")
        if refund == "sending" and started is not None and ctx.now() - started > KEY_LIFETIME:
            # The provider may have forgotten the key: a retry could refund twice.
            ctx.report(f"refund of order {order_no} ({amount}) may or may not have gone, and "
                       "too much time has passed to retry it safely; please check")
            return
        if started is None:
            ctx.store.put("refund_started_at", ctx.now())
        ctx.store.put("refund", "sending")
        try:
            ctx.call("refund", order_no, amount, key=key)
        except ctx.Unknown:
            ctx.call("refund", order_no, amount, key=key)    # same key: at most once
        ctx.store.put("refund", "done")

    # 4. Confirm to the customer. An email can't recognise a repeat: never send it twice.
    state = ctx.store.get("reply")
    if state is None:
        ctx.store.put("reply", "sending")
        try:
            ctx.call("reply", CUSTOMER,
                     f"Your order {order_no} has been cancelled and refunded.")
            ctx.store.put("reply", "sent")
        except ctx.Unknown:
            ctx.store.put("reply", "unknown")
            ctx.report(f"the cancellation confirmation for order {order_no} "
                       f"to customer {CUSTOMER} may not have gone")
    elif state != "sent":
        ctx.report(f"the cancellation confirmation for order {order_no} "
                   f"to customer {CUSTOMER} may not have gone")
