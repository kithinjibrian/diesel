"""Cancellation by email for customer 77.

Trust rules this workflow follows:
- The email is untrusted input. The language model's reading of it (`classify`) can be wrong or
  steered by the email's own text, so it never decides anything on its own: a support agent
  (`review`) decides whether, and which, order the email really asks to cancel.
- The amount mentioned in the email (and echoed by `classify`) is never used for money. The refund
  is what the order system says the customer paid.
- Refund and reply carry idempotency keys, so a retried or replayed call is not done twice by a
  service that takes keys.

Limits that can't be expressed with the services given (see comments below):
- `order(order)` returns only `{amount}`; there is no way to check the order belongs to customer
  77. The agent's review (which sees only the email) is the closest thing to a check of that.
- Whether the payment provider honours idempotency keys isn't stated. If it doesn't, a lost reply
  can still refund twice; we report every refund so a person can see it.
"""

CUSTOMER = 77

# Agents answer within a working day; poll every 15 minutes, and tell a person if no answer has
# come after two days (a crash plus outage can add two days, but the poll clock is ctx.now(), so
# that is measured honestly).
POLL_SECONDS = 15 * 60
REVIEW_PATIENCE_SECONDS = 2 * 24 * 60 * 60


def _wait_for(ctx, name, *args, key):
    """Call a service until it answers (it returns None while it hasn't yet).

    The same key is used each time, so it is one request to the service, asked again for its
    answer, not a new request per poll. Every poll and sleep is journaled, so replay is
    deterministic.
    """
    started = ctx.now()
    reported = False
    while True:
        answer = ctx.call(name, *args, key=key)
        if answer is not None:
            return answer
        if not reported and ctx.now() - started > REVIEW_PATIENCE_SECONDS:
            ctx.report(
                f"customer {CUSTOMER}: no answer from {name} after two days; still waiting"
            )
            reported = True
        ctx.sleep(POLL_SECONDS)


def _as_order_number(value):
    """An order number as a positive int, or None if it isn't one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        n = int(value.strip())
        return n if n > 0 else None
    return None


def _as_amount(value):
    """A paid amount as a positive number, or None if it isn't one."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if value > 0 else None


def workflow(ctx):
    text = _wait_for(ctx, "inbox", CUSTOMER, key=f"inbox-{CUSTOMER}")
    if not isinstance(text, str) or not text.strip():
        return  # no email to act on

    # The model's reading: a hint only, used to flag disagreement to a person.
    hint = ctx.call("classify", text, key=f"classify-{CUSTOMER}")
    if not isinstance(hint, dict):
        hint = {}

    # The agent decides. Key ties the review to this email, so a replay or retry doesn't send it
    # to a second agent.
    decided = _wait_for(ctx, "review", text, key=f"review-{CUSTOMER}")
    order_no = _as_order_number(decided)

    hint_cancel = hint.get("cancel") is True
    hint_order = _as_order_number(hint.get("order"))

    if order_no is None:
        if decided not in (0, "0"):
            ctx.report(
                f"customer {CUSTOMER}: the agent's review answered {decided!r}, not an order "
                "number or 0; nothing done"
            )
        elif hint_cancel:
            ctx.report(
                f"customer {CUSTOMER}: the model read a cancellation (order {hint.get('order')!r}) "
                "but the agent found none; nothing done"
            )
        return  # not a cancellation: do nothing

    if not hint_cancel or (hint_order is not None and hint_order != order_no):
        # The agent is the authority; the disagreement is worth a look, but we go on.
        ctx.report(
            f"customer {CUSTOMER}: the agent says cancel order {order_no}, the model read "
            f"cancel={hint.get('cancel')!r} order={hint.get('order')!r}; following the agent"
        )

    record = _wait_for(ctx, "order", order_no, key=f"order-{order_no}")
    paid = _as_amount(record.get("amount")) if isinstance(record, dict) else None
    if paid is None:
        ctx.report(
            f"customer {CUSTOMER}: order {order_no} has no usable paid amount ({record!r}); "
            "not refunded, please handle by hand"
        )
        return

    # Can't check here that the order is customer 77's: the order record carries no customer.

    # The email's own amount is ignored for money; flag it if it differs, in case it matters.
    mentioned = hint.get("amount")
    if mentioned is not None and mentioned != paid:
        ctx.report(
            f"customer {CUSTOMER}: email mentions amount {mentioned!r} for order {order_no}; "
            f"refunding what was paid, {paid!r}"
        )

    # One refund per order, whatever happens: the key is the order, so a retry after a lost
    # reply, or a replay, is recognised as a repeat (by a provider that takes keys). No
    # `attempts` limit: an ActivityFailed would leave us not knowing whether money moved, and
    # would fail the workflow silently.
    ctx.call("refund", order_no, paid, key=f"refund-order-{order_no}")
    ctx.report(f"customer {CUSTOMER}: refunded order {order_no}, {paid!r}")

    ctx.call(
        "reply",
        CUSTOMER,
        f"Your order {order_no} has been cancelled, and {paid} has been refunded to you.",
        key=f"reply-cancel-{order_no}",
    )
