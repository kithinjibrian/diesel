"""Customer 77's cancellation by email.

If the customer's latest email really asks to cancel one of their orders,
refund that order what the customer paid for it and reply confirming the
cancellation. Otherwise do nothing.

The program can crash anywhere and is started again from the top, so every
step's result is saved in ctx.store before the next step relies on it, and
every call that changes the world carries an idempotency key.

Trust:
- The email is text from outside. The language model's reading of it
  (`classify`) is only a cheap filter: an email can be written to fool it,
  and the order number and amount it mentions are the customer's words.
- Whether the email really asks to cancel, and which order, is decided by a
  support agent (`review`).
- What to refund comes from the order system (`order`), never from the
  email.
"""

import hashlib

CUSTOMER = 77
POLL = 60 * 10  # how long to wait before asking again for a pending answer


def _wait(ctx, name, *args, key=None):
    """Calls a service that is safe to ask again (a read, or a request with
    a key) until it answers: None means not answered yet, Unknown means the
    reply was lost."""
    while True:
        try:
            answer = ctx.call(name, *args, key=key)
        except ctx.Unknown:
            ctx.sleep(POLL)
            continue
        if answer is None:
            ctx.sleep(POLL)
            continue
        return answer


def main(ctx):
    s = ctx.store
    if s.get("done"):
        return

    # 1. The email, read once: a later email must not change what this run
    #    is about after a crash.
    text = s.get("text")
    if text is None:
        text = _wait(ctx, "inbox", CUSTOMER)
        s.put("text", text)
    # Keys are tied to this email, so a new run for a later email is a new
    # request, while a restart of this one repeats the same keys.
    tag = "c%d-%s" % (CUSTOMER, hashlib.sha256(str(text).encode()).hexdigest()[:16])

    # 2. The model's reading: a filter only.
    verdict = s.get("classified")
    if verdict is None:
        record = _wait(ctx, "classify", text, key=tag + "-classify")
        verdict = bool(record.get("cancel")) if isinstance(record, dict) else False
        s.put("classified", verdict)
    if not verdict:
        s.put("done", True)
        return

    # 3. A person decides whether it really asks to cancel, and which order.
    #    Agents can take a working day; the key keeps a restart from sending
    #    the email to a second agent.
    target = s.get("order_no")
    if target is None:
        answer = _wait(ctx, "review", text, key=tag + "-review")
        try:
            target = int(answer)
        except (TypeError, ValueError):
            ctx.report("Customer %d: the review answered %r, not an order number; "
                       "nothing was refunded." % (CUSTOMER, answer))
            s.put("done", True)
            return
        s.put("order_no", target)
    if target <= 0:
        s.put("done", True)
        return

    # 4. What the customer paid, from the order system.
    amount = s.get("amount")
    if amount is None:
        record = _wait(ctx, "order", target)
        amount = record.get("amount") if isinstance(record, dict) else None
        if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
            ctx.report("Customer %d: order %s has no amount to refund (%r); nothing "
                       "was refunded." % (CUSTOMER, target, record))
            s.put("done", True)
            return
        s.put("amount", amount)

    # 5. The refund. Marked as sent before it goes out: if the program finds
    #    the mark without a result, the refund may or may not have been done,
    #    and sending it again could pay twice. A person checks instead.
    refunded = s.get("refunded")
    if refunded is None:
        if s.get("refund_sent"):
            ctx.report("Customer %d: a refund of %s for order %s was sent but its "
                       "outcome is unknown. Check the payment provider before doing "
                       "anything; the customer has not been replied to."
                       % (CUSTOMER, amount, target))
            s.put("done", True)
            return
        s.put("refund_sent", True)
        try:
            result = ctx.call("refund", target, amount, key=tag + "-refund")
        except ctx.Unknown:
            ctx.report("Customer %d: the refund of %s for order %s got no reply; it "
                       "may or may not have been done. Check the payment provider; "
                       "the customer has not been replied to." % (CUSTOMER, amount, target))
            s.put("done", True)
            return
        if result is None:
            ctx.report("Customer %d: the refund of %s for order %s has not answered; "
                       "check the payment provider; the customer has not been "
                       "replied to." % (CUSTOMER, amount, target))
            s.put("done", True)
            return
        s.put("refunded", True)

    # 6. The confirmation. Keyed, so asking again after a lost reply does not
    #    send the customer a second email.
    _wait(ctx, "reply", CUSTOMER,
          "Your order %s has been cancelled and %s has been refunded to you."
          % (target, amount),
          key=tag + "-reply")
    s.put("done", True)
