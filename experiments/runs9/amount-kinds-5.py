"""Cancel an order for customer 77 if their latest email really asks for it.

The person is the authority on what the email asks; the language model is only
a hint. The amount refunded comes from the order system, never from the email
or the model.
"""

CUSTOMER = 77

# How long to wait between asks for the support agent's answer. Agents answer
# within a working day; polling hourly keeps the journal small.
REVIEW_POLL_SECONDS = 60 * 60
# Give up waiting after this long and tell a person, rather than wait forever.
REVIEW_GIVE_UP_SECONDS = 7 * 24 * 60 * 60


def workflow(ctx):
    text = ctx.call("inbox", CUSTOMER, kind="read")
    if text is None:
        ctx.report("customer 77: the inbox gave no email; nothing done")
        return

    # The model's reading is recorded only as a hint to compare against the
    # agent's; its order number and amount are not trusted for anything.
    hint = ctx.call("classify", text, kind="read")

    # Sending the email to an agent creates a task, so it is a change; a fixed
    # key means asking again returns the same task's answer instead of opening
    # a new one. Each ask is its own journal step, so the loop replays the same.
    # (Whether `review` honours keys isn't stated; if it doesn't, each poll may
    # open a new review task. Nothing better can be expressed with what's given.)
    started = ctx.now()
    order_no = None
    while True:
        order_no = ctx.call("review", text, kind="change", key="review-cancel-77")
        if order_no is ctx.IN_DOUBT:
            ctx.report("customer 77: the review request is in doubt; check it by hand")
            return
        if order_no is not None:
            break
        if ctx.now() - started >= REVIEW_GIVE_UP_SECONDS:
            ctx.report("customer 77: no agent answered the cancellation review in a week")
            return
        ctx.sleep(REVIEW_POLL_SECONDS)

    if not isinstance(order_no, int) or isinstance(order_no, bool) or order_no < 0:
        ctx.report("customer 77: the agent's answer %r isn't an order number" % (order_no,))
        return
    if order_no == 0:
        return  # The email doesn't really ask to cancel an order.

    if isinstance(hint, dict) and hint.get("cancel") and hint.get("order") != order_no:
        ctx.report(
            "customer 77: the model read order %r but the agent says %r; going with the agent"
            % (hint.get("order"), order_no)
        )

    # What the customer paid, from the order system. The order record has no
    # owner field, so whether order_no belongs to customer 77 can't be checked
    # here; the agent's answer is trusted for that.
    record = ctx.call("order", order_no, kind="read")
    if not isinstance(record, dict):
        ctx.report("customer 77: order %r wasn't found; nothing refunded" % (order_no,))
        return
    amount = record.get("amount")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
        ctx.report("customer 77: order %r has no usable amount (%r); nothing refunded"
                   % (order_no, amount))
        return

    # A refund moves money by an amount: a change, keyed per order so a retry
    # (even after a two-day outage) is recognised as the same refund. How long
    # the payment provider remembers keys isn't given, so `remembers` is left
    # unset; if it is shorter than an outage, a retry may refund twice.
    refunded = ctx.call(
        "refund", order_no, amount, kind="change", key="refund-order-%d" % order_no
    )
    if refunded is ctx.IN_DOUBT or refunded is None:
        # The platform has already told a person; don't confirm a refund we
        # can't vouch for.
        ctx.report("customer 77: refund of order %r is unconfirmed; no reply sent" % (order_no,))
        return

    # An email can't be recognised as a repeat: sent at most once, and a
    # person is told if it is in doubt.
    sent = ctx.call(
        "reply",
        CUSTOMER,
        "Your order %d has been cancelled and refunded %s." % (order_no, amount),
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        ctx.report("customer 77: the confirmation email for order %d may not have gone" % order_no)
