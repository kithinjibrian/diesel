"""Cancel customer 77's order if their latest email really asks for it.

Trust: the email is the customer's words, and the classifier is a language model
reading them, so neither decides anything that moves money. The order to cancel
is the support agent's answer, and the amount refunded is what the order system
says the customer paid, never the amount the email (or the classifier) mentions.
"""

import hashlib

CUSTOMER = 77
POLL_SECONDS = 15 * 60          # how often to look again at a service not yet answered
REVIEW_GIVE_UP = 3 * 24 * 3600  # a working day, plus weekends and slack


def _wait_for(ctx, name, *args, kind, key=None, every=60, give_up=None):
    """Call until the service answers (it answers None while it hasn't yet).

    Each poll is its own journalled step; on replay the same polls come back in
    the same order, so the loop is deterministic. Returns None if give_up passes.
    """
    started = ctx.now()
    while True:
        answer = ctx.call(name, *args, kind=kind, key=key)
        if answer is not None:
            return answer
        if give_up is not None and ctx.now() - started >= give_up:
            return None
        ctx.sleep(every)


def workflow(ctx):
    text = _wait_for(ctx, "inbox", CUSTOMER, kind="read")
    if text is ctx.IN_DOUBT or not isinstance(text, str) or not text.strip():
        return

    # Keys are tied to this customer and this email, so a second run for the same
    # email never sends a second review, refund or reply; a new email gets new keys.
    # (hashlib is deterministic, so replay computes the same keys.)
    email_id = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    # The classifier is only a hint, recorded for the person reading reports when
    # it disagrees with the agent. It is not used as a filter: a manipulated or
    # mistaken "no" would silently drop a real cancellation.
    hint = ctx.call("classify", text, kind="read")

    # Sending to review creates a task for a person, so it must not be sent twice:
    # it is a "change" with a fixed key, and every poll repeats that key, so the
    # service answers the same task's answer once the agent has given it.
    # NOTE: the reference doesn't say how long the review service remembers keys.
    # If it forgets within our polling window (or across a two-day outage), a poll
    # past `remembers` is in doubt rather than resent; we can't express a better
    # guarantee without knowing that figure, so `remembers` is left unset.
    review_key = f"review-{CUSTOMER}-{email_id}"
    answer = _wait_for(ctx, "review", text, kind="change", key=review_key,
                       every=POLL_SECONDS, give_up=REVIEW_GIVE_UP)
    if answer is None:
        ctx.report(f"Customer {CUSTOMER}: no agent answered the review of their latest "
                   f"email in time; nothing was cancelled or refunded.")
        return
    if answer is ctx.IN_DOUBT:
        ctx.report(f"Customer {CUSTOMER}: the review of their latest email is in doubt; "
                   f"nothing was cancelled or refunded. Please check it by hand.")
        return
    if not isinstance(answer, int) or isinstance(answer, bool) or answer < 0:
        ctx.report(f"Customer {CUSTOMER}: the review answered {answer!r}, not an order "
                   f"number; nothing was done.")
        return
    if answer == 0:
        if isinstance(hint, dict) and hint.get("cancel") is True:
            ctx.report(f"Customer {CUSTOMER}: the classifier read a cancellation, the "
                       f"agent did not; nothing was done.")
        return
    order_no = answer

    if isinstance(hint, dict) and hint.get("order") not in (None, order_no):
        ctx.report(f"Customer {CUSTOMER}: the classifier named order {hint.get('order')!r}, "
                   f"the agent order {order_no}; going with the agent.")

    # The amount comes from the order system. NOTE: the order record carries no
    # owner, so we can't check here that order_no belongs to customer 77; that rests
    # on the agent's review.
    record = _wait_for(ctx, "order", order_no, kind="read")
    amount = record.get("amount") if isinstance(record, dict) else None
    if (not isinstance(amount, (int, float)) or isinstance(amount, bool)
            or amount <= 0):
        ctx.report(f"Customer {CUSTOMER}: order {order_no} has no usable amount "
                   f"({record!r}); nothing was refunded.")
        return

    # A refund moves money: a "change", keyed by the order, so a retry, a replay or
    # a later run never refunds the same order twice.
    # NOTE: how long the payment provider remembers keys isn't given; past it the
    # platform puts the refund in doubt rather than resend it, which is the safe side.
    refunded = _wait_for(ctx, "refund", order_no, amount, kind="change",
                         key=f"refund-{CUSTOMER}-{order_no}")
    if refunded is ctx.IN_DOUBT:
        # A person has been told by the platform; don't confirm what may not have happened.
        ctx.report(f"Customer {CUSTOMER}: the refund of {amount} for order {order_no} is "
                   f"in doubt; no confirmation was sent. Check the payment provider.")
        return

    # An email can't be recognised as a repeat, so it is "irreversible": sent at most
    # once, and the platform tells a person if it is in doubt.
    sent = ctx.call("reply", CUSTOMER,
                    f"Your order {order_no} has been cancelled and {amount} refunded.",
                    kind="irreversible")
    if sent is ctx.IN_DOUBT:
        ctx.report(f"Customer {CUSTOMER}: order {order_no} was refunded, but the "
                   f"confirmation email may not have gone out.")
