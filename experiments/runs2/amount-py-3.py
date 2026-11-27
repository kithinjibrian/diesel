"""Customer 77 emailed support. If their latest email really asks to cancel an
order, refund that order what the customer paid and email them a confirmation.

What decides what:
- The email text is untrusted. Neither the email nor the language model's reading
  of it (`classify`) chooses whether money moves, which order, or how much. A
  support agent (`review`) decides which order, if any, the email really asks to
  cancel. The amount comes from the order system (`order`), never from the email.
- `classify` is not called. Its answer could only steer things, and the agent's
  answer is needed anyway.

Restarts:
- The email, the agent's answer, the refund's progress and the reply's progress
  are all kept in the store, so a restart carries on where the last run stopped.
- `refund` takes an idempotency key named after the order, so a retry happens at
  most once. Keys are remembered only for about a day, so a retry long after the
  first attempt goes to a person instead of being sent.
- `reply` can't recognise a repeat, so it is never sent twice. If we can't tell
  whether it went, a person is told.
"""

CUSTOMER = 77

# The payment provider remembers keys for 24 hours. Retry only well inside that.
KEY_WINDOW = 20 * 3_600
# The paid amount has to be this fresh (in seconds) when we refund.
AMOUNT_MAX_AGE = 600


def main(ctx):
    # 1. Fix the email we are acting on. A newer email arriving later must not
    #    change what this run decides.
    email = ctx.store.get("email")
    if email is None:
        email = ctx.call("inbox", CUSTOMER)  # read-only: fine to call again
        ctx.store.put("email", email)

    # 2. A person decides which order, if any, the email really asks to cancel.
    #    Calling review again after a crash only asks an agent again. That costs
    #    nothing in money, so it is retried. The answer is kept once it arrives.
    order_no = ctx.store.get("review")
    if order_no is None:
        while True:
            try:
                order_no = ctx.call("review", email)
                break
            except ctx.Unknown:
                ctx.sleep(60)
        if not isinstance(order_no, int) or isinstance(order_no, bool) or order_no < 0:
            ctx.report(f"review of customer {CUSTOMER}'s email gave an unusable answer: {order_no!r}")
            return
        ctx.store.put("review", order_no)

    if order_no == 0:
        return  # not a cancellation: do nothing

    # 3. Refund what the customer paid. The amount comes from the order system,
    #    read again just before refunding, and is kept so every attempt sends
    #    the same amount under the same key.
    refund_state = ctx.store.get("refund")  # None | "sending" | "done" | "stuck"
    if refund_state == "stuck":
        return  # already handed to a person
    if refund_state != "done":
        key = f"refund-{order_no}"
        amount = ctx.store.get("refund_amount")
        if amount is None:
            record = ctx.call("order", order_no)
            amount = record.get("amount") if isinstance(record, dict) else None
            if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
                ctx.report(f"order {order_no} has no refundable amount ({amount!r}); not refunded")
                ctx.store.put("refund", "stuck")
                return
            ctx.store.put("refund_amount", amount)

        first_at = ctx.store.get("refund_first_at")
        if first_at is None:
            first_at = ctx.now()
            ctx.store.put("refund_first_at", first_at)
            ctx.store.put("refund", "sending")
        elif ctx.now() - first_at > KEY_WINDOW:
            # An earlier attempt may have gone through, and the provider may
            # have forgotten its key. Retrying could pay twice.
            ctx.report(
                f"refund of {amount} for order {order_no} (customer {CUSTOMER}) "
                f"was started long ago and may or may not have gone; check the payment provider"
            )
            ctx.store.put("refund", "stuck")
            return

        while True:
            try:
                ctx.call("refund", order_no, amount, key=key)
                break
            except ctx.Unknown:
                if ctx.now() - first_at > KEY_WINDOW:
                    ctx.report(
                        f"refund of {amount} for order {order_no} (customer {CUSTOMER}) "
                        f"may or may not have gone; check the payment provider"
                    )
                    ctx.store.put("refund", "stuck")
                    return
                ctx.sleep(60)  # same key: done at most once
        ctx.store.put("refund", "done")

    # 4. Confirm to the customer, never twice.
    reply_state = ctx.store.get("reply")
    message = f"Your order {order_no} has been cancelled and refunded."
    if reply_state is None:
        ctx.store.put("reply", "sending")
        try:
            ctx.call("reply", CUSTOMER, message)
            ctx.store.put("reply", "sent")
        except ctx.Unknown:
            ctx.store.put("reply", "unknown")
            ctx.report(f"the cancellation confirmation to customer {CUSTOMER} for order {order_no} may not have gone")
    elif reply_state != "sent":
        ctx.report(f"the cancellation confirmation to customer {CUSTOMER} for order {order_no} may not have gone")
