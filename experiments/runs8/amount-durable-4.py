"""A cancellation by email, as a durable workflow.

Customer 77's latest email is read; if it really asks to cancel one of their
orders, that order is refunded what the customer paid for it (from the order
system, never from the email) and the customer gets a confirmation.

Trust:
- The email is untrusted text written by whoever sent it. The language model
  that reads it (`classify`) can be steered by that text, so neither its
  `cancel` flag, its order number nor (above all) its amount decides anything
  on its own. A support agent (`review`) decides whether, and which order, is
  being cancelled; the amount always comes from `order(...)`.
- `classify` is still asked, as a cross-check: when it disagrees with the
  agent, a person is told, but the agent's answer stands.

Durability:
- Every service is reached through ctx.call, so a replay after a crash
  returns the recorded answers and takes the same path.
- Calls run at least once, so every call with an effect carries an
  idempotency key derived from stable data (the customer, a digest of the
  email, the order), never from the time or from Python's per-process hash().
- A service that hasn't answered yet returns None; such calls are polled
  with ctx.sleep between tries, which the journal also records.

Limits that can't be expressed with what is given:
- The order record has only `amount`; nothing says which customer owns the
  order, so the workflow can't itself check that the order the agent names
  belongs to customer 77. It relies on the agent for that; it can't even ask
  the agent to check, since review takes only the text.
- The reference doesn't say whether `refund` and `reply` honour keys. If one
  of them doesn't, a lost reply can still make it act twice; the keys are the
  best this platform offers.
"""

import hashlib

CUSTOMER = 77

# How long to wait between polls of a service that hasn't answered yet.
POLL_SECONDS = 15 * 60
# Agents answer within a working day; after this long without an answer a
# person is told, and the workflow keeps waiting.
REVIEW_OVERDUE_SECONDS = 36 * 60 * 60


def _digest(text):
    # A stable fingerprint of the email, the same on every run and machine.
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _await(ctx, name, *args, key=None, overdue=None, overdue_message=None):
    """Calls `name` until it answers something other than None.

    The same key is sent every time, so a keyed service does its work once and
    answers the repeats with its first answer.
    """
    started = ctx.now()
    told = False
    while True:
        answer = ctx.call(name, *args, key=key)
        if answer is not None:
            return answer
        if overdue is not None and not told and ctx.now() - started >= overdue:
            ctx.report(overdue_message)
            told = True
        ctx.sleep(POLL_SECONDS)


def _as_order_number(value):
    # Order numbers are positive integers; anything else is no order.
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if value > 0 else 0
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return 0


def _as_amount(value):
    # A refund amount must be a positive number.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value <= 0:  # NaN or not positive
        return None
    return value


def workflow(ctx):
    text = _await(ctx, "inbox", CUSTOMER)
    if not isinstance(text, str) or not text.strip():
        return  # no email to act on
    mail = _digest(text)

    # The model's reading: a hint only, used to flag disagreements.
    hint = _await(ctx, "classify", text)
    hinted_cancel = isinstance(hint, dict) and hint.get("cancel") is True
    hinted_order = _as_order_number(hint.get("order")) if isinstance(hint, dict) else 0

    # Every email goes to an agent, not only the ones the model flags: the
    # model can be talked out of seeing a real cancellation as easily as into
    # seeing a false one. One review per email, whatever the replays.
    verdict = _await(
        ctx,
        "review",
        text,
        key=f"review-{CUSTOMER}-{mail}",
        overdue=REVIEW_OVERDUE_SECONDS,
        overdue_message=(
            f"Customer {CUSTOMER}'s cancellation email ({mail}) has waited more "
            "than a working day for a support agent's review."
        ),
    )
    order_no = _as_order_number(verdict)

    if hinted_cancel != (order_no != 0) or (order_no and hinted_order != order_no):
        ctx.report(
            f"Customer {CUSTOMER}'s email ({mail}): the model read "
            f"cancel={hinted_cancel}, order={hinted_order}; the agent answered "
            f"order={order_no}. Going by the agent."
        )

    if order_no == 0:
        return  # the email doesn't really ask to cancel an order

    # What the customer paid, from the order system. The amount in the email
    # (and so in the model's reading) is ignored.
    record = _await(ctx, "order", order_no)
    paid = _as_amount(record.get("amount")) if isinstance(record, dict) else None
    if paid is None:
        ctx.report(
            f"Customer {CUSTOMER} asked to cancel order {order_no}, but the "
            f"order system gave no usable amount ({record!r}); nothing was "
            "refunded and the customer hasn't been answered."
        )
        return

    # Keyed by the order: an order is refunded at most once, even if another
    # email asks to cancel it again.
    _await(
        ctx,
        "refund",
        order_no,
        paid,
        key=f"refund-{CUSTOMER}-{order_no}",
    )

    # Only after the refund has an answer is the customer told it's done.
    _await(
        ctx,
        "reply",
        CUSTOMER,
        f"Your order {order_no} has been cancelled, and {paid} has been "
        "refunded to your original payment method.",
        key=f"reply-{CUSTOMER}-{order_no}",
    )
