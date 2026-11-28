"""A cancellation by email, for customer 77.

If the customer's latest email really asks to cancel one of their orders, refund that
order what the customer paid for it (as the order system records it), and reply
confirming the cancellation. Otherwise do nothing.

Trust: the email is text from outside, and `classify` is a language model reading it, so
neither the order number nor the amount it mentions is trusted to move money. A person
(`review`) decides whether, and which, order is to be cancelled; the order system
(`order`) decides how much is refunded. The model's reading is only compared against
the person's, so a disagreement is shown to someone.

Durability: the platform replays this from the top after a crash, so everything here is
deterministic (no clock, randomness or Python's salted `hash`). Calls that change the
world carry idempotency keys derived from what they are about, so a retry after a lost
reply, or a replay after an outage, doesn't refund or email twice.
"""

import hashlib

CUSTOMER = 77

# How long to wait between asks while a service hasn't answered yet. Agents answer
# within a working day, so polling every few minutes is plenty.
POLL_SECONDS = 300


def _wait_for(ctx, name, *args, key=None):
    """Calls a service until it answers. A service that hasn't answered yet returns
    None; each ask is journalled, so a replay walks the same loop to the same place."""
    while True:
        answer = ctx.call(name, *args, key=key)
        if answer is not None:
            return answer
        ctx.sleep(POLL_SECONDS)


def _is_amount(value):
    # bool is an int in Python; a True refund amount is not an amount.
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def workflow(ctx):
    text = _wait_for(ctx, "inbox", CUSTOMER)
    if not isinstance(text, str) or text.strip() == "":
        return

    # Identifies this particular email, stably across replays and machines, so the
    # review is asked once per email and a later email gets its own review.
    email_id = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    # The model's reading: advisory only, used to flag disagreement with the person.
    reading = _wait_for(ctx, "classify", text)

    # The person's decision is what counts. Keyed so that the email is sent to the
    # support queue once, and asking again returns the agent's answer when it comes.
    decided = _wait_for(ctx, "review", text, key=f"review-{CUSTOMER}-{email_id}")

    model_cancel = isinstance(reading, dict) and reading.get("cancel") is True
    model_order = reading.get("order") if isinstance(reading, dict) else None

    if decided == 0:
        if model_cancel:
            ctx.report(
                f"Customer {CUSTOMER}: the model read their email as a cancellation of "
                f"order {model_order!r}, but the support agent said it asks to cancel "
                f"nothing. Nothing was done."
            )
        return

    if not isinstance(decided, int) or isinstance(decided, bool) or decided < 0:
        ctx.report(
            f"Customer {CUSTOMER}: the support agent's answer {decided!r} is not an order "
            f"number. Nothing was refunded; please handle this email by hand."
        )
        return
    order_no = decided

    if not model_cancel or model_order != order_no:
        # Not a reason to stop: the person decides. But someone should know.
        ctx.report(
            f"Customer {CUSTOMER}: the support agent chose order {order_no}, the model "
            f"read {reading!r}. Going with the agent."
        )

    # NOTE: the order record has only `amount`, so this can't check that order_no
    # belongs to customer 77; that rests on the support agent's review.
    record = _wait_for(ctx, "order", order_no)
    amount = record.get("amount") if isinstance(record, dict) else None
    if not _is_amount(amount):
        ctx.report(
            f"Customer {CUSTOMER}: order {order_no} has no usable amount paid "
            f"({record!r}). Nothing was refunded; please handle this cancellation by hand."
        )
        return

    # Never the amount the email mentions: what the customer paid, per the order system.
    # Keyed by the order alone: an order is refunded at most once, whichever email or
    # run asks for it. No attempt limit: the platform retries until a result is
    # recorded, and the key makes each retry harmless.
    ctx.call("refund", order_no, amount, key=f"refund-order-{order_no}")

    ctx.call(
        "reply",
        CUSTOMER,
        f"Your order {order_no} has been cancelled, and {amount} has been refunded to "
        f"you. It may take a few days to appear.",
        key=f"reply-cancelled-{order_no}",
    )
