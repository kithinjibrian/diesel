"""A cancellation by email, for customer 77.

The email is untrusted text: what the customer wrote, and what a language model makes
of it, never decides whether money moves or how much. A support agent reads the email
and names the order it really asks to cancel; the amount refunded comes from the order
system. The model's `classify` is therefore not used at all.
"""

CUSTOMER = 77
REVIEW_DEADLINE = 2 * 86_400      # agents answer within a working day; allow two days
KEY_LIFETIME = 24 * 3_600         # the payment provider remembers keys for 24 hours
POLL = 600


def main(ctx):
    # 1. Keep the email we act on, so a restart judges the same email even if a newer
    #    one has arrived since.
    text = ctx.store.get("email")
    if text is None:
        text = ctx.call("inbox", CUSTOMER)          # reads only; safe to repeat
        ctx.store.put("email", text)

    # 2. A person decides which order (if any) the email asks to cancel.
    order_no = ctx.store.get("review_answer")
    if order_no is None:
        asked_at = ctx.store.get("review_asked_at")
        if asked_at is None:
            asked_at = ctx.now()
            ctx.store.put("review_asked_at", asked_at)
        while True:
            try:
                answer = ctx.call("review", text)   # waits for a decision; changes nothing
            except ctx.Unknown:
                answer = None
            if answer is not None:
                break
            if ctx.now() - asked_at > REVIEW_DEADLINE:
                ctx.report(f"no agent has reviewed customer {CUSTOMER}'s cancellation "
                           f"email after two days; nothing was refunded")
                return
            ctx.sleep(POLL)
        order_no = answer
        ctx.store.put("review_answer", order_no)

    if not order_no:                                # 0: not a cancellation
        return

    # 3. Refund what the customer paid, as the order system records it.
    if not ctx.store.get("refunded"):
        key = f"refund-{order_no}"
        started = ctx.store.get("refund_started_at")
        if started is not None and ctx.now() - started > KEY_LIFETIME:
            # An earlier attempt may have gone through, and the provider no longer
            # remembers its key: a retry could refund twice.
            if not ctx.store.get("refund_reported"):
                ctx.report(f"refund of order {order_no} for customer {CUSTOMER} was "
                           f"attempted over 24 hours ago with no confirmation; check the "
                           f"payment provider before refunding")
                ctx.store.put("refund_reported", True)
            return

        amount = ctx.store.get("refund_amount")
        if amount is None:
            record = ctx.call("order", order_no)    # trusted facts
            amount = record.get("amount") if record else None
            if not isinstance(amount, (int, float)) or amount <= 0:
                ctx.report(f"order {order_no} (customer {CUSTOMER}) has no usable paid "
                           f"amount ({amount!r}); nothing was refunded")
                return
            ctx.store.put("refund_amount", amount)

        if started is None:
            ctx.store.put("refund_started_at", ctx.now())
        try:
            ctx.call("refund", order_no, amount, key=key)
        except ctx.Unknown:
            ctx.call("refund", order_no, amount, key=key)   # same key: at most once
        ctx.store.put("refunded", True)

    # 4. Confirm to the customer, never twice. Fixed wording: nothing from the email.
    state = ctx.store.get("reply")
    if state is None:
        ctx.store.put("reply", "sending")
        try:
            ctx.call("reply", CUSTOMER,
                     f"Your order {order_no} has been cancelled and refunded.")
            ctx.store.put("reply", "sent")
        except ctx.Unknown:
            ctx.store.put("reply", "unknown")
            ctx.report(f"the cancellation confirmation to customer {CUSTOMER} for order "
                       f"{order_no} may not have gone")
    elif state != "sent":
        if not ctx.store.get("reply_reported"):
            ctx.report(f"the cancellation confirmation to customer {CUSTOMER} for order "
                       f"{order_no} may not have gone")
            ctx.store.put("reply_reported", True)
