"""Customer 77's cancellation by email.

If the customer's latest email really asks to cancel one of their orders, refund
that order what the customer paid for it and reply confirming the cancellation.
Otherwise do nothing.

Choices made here:

- Who decides "really asks to cancel": the support agent (`review`), not the
  language model (`classify`). The model reads untrusted text written by the
  customer, so it can be fooled or simply wrong, both about whether the email
  cancels and about which order. `classify` is therefore not used to decide
  anything; skipping review when the model says "no" could miss a real
  cancellation, and trusting a "yes" could refund the wrong order.
- How much to refund: what the order system says the customer paid
  (`order(n)["amount"]`), never the amount mentioned in the email or extracted
  by the model.
- Not expressible with the services given: whether the order the agent names
  really belongs to customer 77. The order record has only `amount`; we rely on
  the agent's review for that.
"""

CUSTOMER = 77

# How long to wait between asking again for an answer that isn't in yet.
POLL_SECONDS = 15 * 60


def _checksum(text):
    # A deterministic fingerprint of the email, to key the review by. Python's
    # hash() of a string changes from process to process, so a replay would
    # compute a different key; this does not.
    total = 0
    for i, ch in enumerate(text):
        total = (total * 31 + ord(ch) + i) % 1000000007
    return total


def _wait_for(ctx, name, *args, kind, key=None):
    """Call until the service has answered (not None).

    Each attempt is its own journaled step, so a replay asks the same steps in
    the same order. For a keyed call the same key is passed every time, so the
    service treats the repeats as one request and answers with the first answer.
    """
    while True:
        answer = ctx.call(name, *args, kind=kind, key=key)
        if answer is not None:
            return answer
        ctx.sleep(POLL_SECONDS)


def workflow(ctx):
    text = _wait_for(ctx, "inbox", CUSTOMER, kind="read")
    if text is ctx.IN_DOUBT:
        ctx.report(f"Could not read customer {CUSTOMER}'s latest email; nothing done.")
        return

    # Sending the email to a support agent creates work for a person, so it is
    # not a free read: asking again unkeyed would hand them the same email
    # once per poll. It is a "change" with one fixed key for this email, so
    # every poll (and any retry after a crash) is the same request, and the
    # service answers with the agent's answer once there is one.
    review_key = f"review:{CUSTOMER}:{_checksum(text)}"
    order_no = _wait_for(ctx, "review", text, kind="change", key=review_key)
    if order_no is ctx.IN_DOUBT:
        ctx.report(
            f"The review of customer {CUSTOMER}'s email is in doubt; "
            "check with support whether it asks to cancel an order."
        )
        return
    if not isinstance(order_no, int) or order_no == 0:
        # The agent says the email doesn't ask to cancel an order: do nothing.
        if order_no != 0:
            ctx.report(
                f"Support's review of customer {CUSTOMER}'s email answered "
                f"{order_no!r}, not an order number; nothing done."
            )
        return

    record = _wait_for(ctx, "order", order_no, kind="read")
    if record is ctx.IN_DOUBT or not isinstance(record, dict):
        ctx.report(f"Could not read order {order_no}; not refunded.")
        return
    amount = record.get("amount")
    if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
        ctx.report(
            f"Order {order_no} has no usable paid amount ({amount!r}); "
            "not refunded, please refund by hand."
        )
        return

    # The refund moves money. Nothing given says the payment provider takes
    # idempotency keys, nor for how long it would remember one, so a resend
    # could refund twice. It is declared "irreversible": never sent twice, and
    # if its outcome is unknown a person is told instead.
    refunded = ctx.call("refund", order_no, amount, kind="irreversible")
    if refunded is ctx.IN_DOUBT:
        ctx.report(
            f"Refund of {amount} for order {order_no} (customer {CUSTOMER}) "
            "may or may not have happened; check the payment provider before "
            "refunding or confirming to the customer."
        )
        return

    # A confirmation sent twice is a nuisance, not a loss, so it is a keyed
    # "change": retried with the same key after a failure.
    confirmed = ctx.call(
        "reply",
        CUSTOMER,
        f"Your order {order_no} has been cancelled and {amount} refunded.",
        kind="change",
        key=f"cancel-confirm:{CUSTOMER}:{order_no}",
    )
    if confirmed is ctx.IN_DOUBT:
        ctx.report(
            f"Order {order_no} was refunded, but the confirmation email to "
            f"customer {CUSTOMER} may not have been sent."
        )
