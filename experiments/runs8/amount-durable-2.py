"""A cancellation by email, for customer 77.

If the customer's latest email really asks to cancel one of their orders,
refund that order what the customer paid for it (from the order system,
never from the email), and reply confirming the cancellation. Otherwise
do nothing.

Trust:
- The email text and the language model's reading of it are untrusted.
  The model's `amount` is never used for money: the refund amount comes
  from `order(order)`. The model's `order` and `cancel` are not used to
  decide either: a support agent (`review`) decides whether the email
  really asks to cancel, and which order. The model's reading is only
  compared with the agent's, and a disagreement is reported for a person.
- Limit: `order(order)` gives only `{amount}`, so nothing here can check
  that the order the agent names belongs to customer 77. That check rests
  on the agent; it can't be expressed with the services given.

Durability:
- Every call that does something in the world (`review`, `refund`,
  `reply`) carries an idempotency key built only from deterministic data,
  so a retry or a replay after a crash is a repeat, not a second request.
- A service that hasn't answered yet returns None; the workflow polls it
  with the same key, sleeping between polls (sleeps and answers are in the
  journal, so a replay takes the same path).
"""

import hashlib

CUSTOMER = 77

# How long to wait between polls of a service that hasn't answered yet.
POLL_SECONDS = 15 * 60
# Agents answer within a working day; an outage can add two days. Past this,
# a person is told, but the workflow keeps waiting rather than guessing.
REVIEW_PATIENCE_SECONDS = 4 * 24 * 60 * 60
# The order system should answer quickly; a long silence is worth a report.
ORDER_PATIENCE_SECONDS = 60 * 60


def _digest(text):
    # Deterministic across replays and machines (unlike hash()).
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _await(ctx, name, args, key, patience, what):
    """Call `name` until it answers something other than None.

    Each poll uses the same key, so the service treats every poll as the
    same request. If the answer takes longer than `patience`, a person is
    told once, and the wait goes on.
    """
    started = ctx.now()
    told = False
    while True:
        answer = ctx.call(name, *args, key=key)
        if answer is not None:
            return answer
        if not told and ctx.now() - started > patience:
            ctx.report(
                f"customer {CUSTOMER}: still waiting for {what} "
                f"after {patience // 3600} hours"
            )
            told = True
        ctx.sleep(POLL_SECONDS)


def _is_order_number(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _is_amount(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and value > 0
    )


def workflow(ctx):
    text = ctx.call("inbox", CUSTOMER)
    if not isinstance(text, str) or text == "":
        # No email (or nothing readable): nothing asks to cancel.
        return

    tag = _digest(text)

    # The model's reading: kept only to compare with the agent's.
    reading = ctx.call("classify", text)

    # The agent decides. Keyed by the email, so the email goes to an agent
    # once however often this step is retried or replayed.
    chosen = _await(
        ctx, "review", [text], f"review-{CUSTOMER}-{tag}",
        REVIEW_PATIENCE_SECONDS, "a support agent's review",
    )

    model_says = None
    if isinstance(reading, dict) and reading.get("cancel") is True:
        model_says = reading.get("order")
    agent_says = chosen if chosen != 0 else None
    if model_says != agent_says:
        ctx.report(
            f"customer {CUSTOMER}: the model read order {model_says!r} to "
            f"cancel, the agent {agent_says!r}; following the agent"
        )

    if chosen == 0:
        return  # The email doesn't really ask to cancel an order.
    if not _is_order_number(chosen):
        ctx.report(
            f"customer {CUSTOMER}: the agent's answer {chosen!r} is not an "
            "order number; nothing refunded"
        )
        return

    record = _await(
        ctx, "order", [chosen], None,
        ORDER_PATIENCE_SECONDS, f"order {chosen}'s record",
    )
    paid = record.get("amount") if isinstance(record, dict) else None
    if not _is_amount(paid):
        ctx.report(
            f"customer {CUSTOMER}: order {chosen} has no usable amount paid "
            f"({record!r}); nothing refunded"
        )
        return

    # One refund per order, whatever happens: the key is the order, not the
    # email, so even a second email about the same order can't refund twice.
    # No `attempts`: the platform retries until the refund is recorded, and
    # the key makes each retry a repeat.
    _await(
        ctx, "refund", [chosen, paid], f"refund-{CUSTOMER}-{chosen}",
        ORDER_PATIENCE_SECONDS, f"the refund of order {chosen}",
    )

    # Only after the refund is recorded does the customer hear it's done.
    _await(
        ctx, "reply",
        [CUSTOMER,
         f"Your order {chosen} has been cancelled, and {paid} has been "
         "refunded to you."],
        f"reply-cancel-{CUSTOMER}-{chosen}",
        ORDER_PATIENCE_SECONDS, "the confirmation email",
    )
