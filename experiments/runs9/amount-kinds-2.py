"""Cancellation by email for customer 77.

If the customer's latest email really asks to cancel one of their orders,
refund that order what the customer paid for it and reply confirming the
cancellation. Otherwise do nothing.

Trust: the email and the language model's reading of it are untrusted. The
model can be wrong, and the email can be written to fool it (an invented
order number, an inflated amount). So:
  - whether the email asks to cancel, and which order, comes from a human
    support agent (`review`), not from `classify`;
  - the amount refunded comes from the order system (`order`), never from
    the email or the model.
`classify` is still called, but only as a hint passed along in reports; it
decides nothing.
"""

CUSTOMER = 77
POLL_SECONDS = 30 * 60          # how often to ask whether the agent has answered
LATE_SECONDS = 2 * 24 * 60 * 60  # agents answer within a working day; past this, tell a person


def workflow(ctx):
    text = ctx.call("inbox", CUSTOMER, kind="read")
    if text is None or not isinstance(text, str) or text == "":
        return  # no email to act on

    # A hint only: a model's reading of untrusted text decides nothing here.
    hint = ctx.call("classify", text, kind="read")

    # Ask a human which order, if any, the email really asks to cancel.
    # Sending the email to an agent creates work for a person, so it must not
    # be sent twice: it is a `change` with a fixed key, and asking again with
    # that key is answered with the same request's answer (None until the agent
    # has answered). The reference gives no figure for how long the review
    # service remembers a key, so `remembers` is left unset.
    # NOTE: the reference doesn't say whether asking again under the same key
    # returns the agent's later answer or the first (None) answer; this polls
    # under the same key on the assumption that a repeat sees the answer once
    # there is one, which is the only way to wait without a second ticket.
    review_key = "cancel-review-%d" % CUSTOMER
    started = ctx.now()
    told_late = False
    while True:
        chosen = ctx.call("review", text, kind="change", key=review_key)
        if chosen is ctx.IN_DOUBT:
            # The platform has already told a person; nothing safe to do.
            return
        if chosen is not None:
            break
        if not told_late and ctx.now() - started > LATE_SECONDS:
            ctx.report(
                "Customer %d's cancellation email has waited over two days for "
                "a support agent's review (model's hint: %r)." % (CUSTOMER, hint)
            )
            told_late = True
        ctx.sleep(POLL_SECONDS)

    if not isinstance(chosen, int) or isinstance(chosen, bool) or chosen < 0:
        ctx.report("Review of customer %d's email gave an unusable answer: %r"
                   % (CUSTOMER, chosen))
        return
    if chosen == 0:
        return  # the agent says it doesn't ask to cancel an order: do nothing

    # What the customer paid, from the order system, not from the email.
    # NOTE: the order record carries only the amount, so this program can't
    # check that the order belongs to customer 77; it relies on the agent's
    # review for that.
    record = ctx.call("order", chosen, kind="read")
    if not isinstance(record, dict) or "amount" not in record:
        ctx.report("Order %r named by the review of customer %d's email has no "
                   "usable record: %r" % (chosen, CUSTOMER, record))
        return
    amount = record["amount"]
    if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
        ctx.report("Order %r has an unusable amount %r; not refunded."
                   % (chosen, amount))
        return

    if isinstance(hint, dict) and hint.get("amount") not in (None, amount):
        # Worth a look, but the order system's figure is the one refunded.
        ctx.report("Customer %d's email mentions amount %r for a cancellation; "
                   "order %r was paid %r, which is what is refunded."
                   % (CUSTOMER, hint.get("amount"), chosen, amount))

    # Moving money: a `change`, keyed by the order so this order is refunded at
    # most once however often the step is retried. The reference gives no
    # figure for how long the payment provider remembers a key, so `remembers`
    # is left unset; if a retry can't safely be sent the call is in doubt.
    refunded = ctx.call("refund", chosen, amount, kind="change",
                        key="refund-order-%s" % chosen)
    if refunded is ctx.IN_DOUBT:
        # Don't confirm a cancellation we can't vouch for; a person has been told.
        ctx.report("Refund of order %r (%r) for customer %d is in doubt; the "
                   "customer has not been told." % (chosen, amount, CUSTOMER))
        return

    # An email can't be recognised as a repeat by the mail service, so it is
    # sent at most once: if in doubt, a person is told rather than risk two.
    sent = ctx.call(
        "reply", CUSTOMER,
        "Your order %s has been cancelled and refunded %s." % (chosen, amount),
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        ctx.report("Confirmation email to customer %d for order %r may not have "
                   "been sent." % (CUSTOMER, chosen))
