"""Cancel customer 77's order if their latest email really asks for it.

Rules this workflow keeps:
- The language model's reading (`classify`) is a hint, never the authority: whether the
  email asks to cancel, and which order, is decided by a support agent (`review`).
- The refund amount is what the order system says the customer paid (`order`), never the
  amount mentioned in the email or extracted by the model.
- The customer is told the order is cancelled only once the refund has surely been made.
"""

CUSTOMER = 77

# How often to look again for a support agent's answer, and when to tell a person that
# the answer is overdue (agents answer within a working day; allow a margin).
POLL_SECONDS = 15 * 60
OVERDUE_SECONDS = 36 * 60 * 60


def _wait_for_review(ctx, text):
    """Ask a support agent which order the email really asks to cancel; wait for the answer.

    `review` hands the email to an agent and answers None until the agent has answered.
    It is declared "read": it changes nothing in the customer's account, so asking again
    is harmless. (If the review service opened a new ticket per call, polling would make
    duplicate tickets; the reference gives no way to ask "is my earlier request answered"
    separately, so this is the best that can be expressed here.)
    """
    started = ctx.now()
    told_overdue = False
    while True:
        answer = ctx.call("review", text, kind="read")
        if answer is not None:
            return answer
        if not told_overdue and ctx.now() - started > OVERDUE_SECONDS:
            ctx.report(
                f"Customer {CUSTOMER}: the support review of their cancellation email "
                f"has had no answer for over {OVERDUE_SECONDS // 3600} hours; still waiting."
            )
            told_overdue = True
        ctx.sleep(POLL_SECONDS)


def _is_order_number(value):
    # bool is a subclass of int in Python; True must not pass as order 1.
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def workflow(ctx):
    text = ctx.call("inbox", CUSTOMER, kind="read")
    if not isinstance(text, str) or not text.strip():
        return  # no email to act on

    # The model's reading is kept only to cross-check the agent's decision.
    hint = ctx.call("classify", text, kind="read")

    # Always ask an agent, even when the model says "not a cancellation": the model can
    # miss a real request as easily as it can invent one.
    decided = _wait_for_review(ctx, text)
    if decided == 0:
        return  # an agent says the email doesn't ask to cancel an order
    if not _is_order_number(decided):
        ctx.report(
            f"Customer {CUSTOMER}: the support review answered {decided!r}, which is not "
            f"an order number; nothing was refunded."
        )
        return
    order_no = decided

    if isinstance(hint, dict) and hint.get("cancel") and hint.get("order") != order_no:
        # Not a reason to stop (the agent decides), but worth a person's look.
        ctx.report(
            f"Customer {CUSTOMER}: the model read order {hint.get('order')!r}, the agent "
            f"chose order {order_no}. Going with the agent."
        )

    record = ctx.call("order", order_no, kind="read")
    if not isinstance(record, dict):
        ctx.report(
            f"Customer {CUSTOMER}: order {order_no} was not found in the order system; "
            f"nothing was refunded."
        )
        return
    paid = record.get("amount")
    if isinstance(paid, bool) or not isinstance(paid, (int, float)) or paid <= 0:
        ctx.report(
            f"Customer {CUSTOMER}: order {order_no} has no usable paid amount ({paid!r}); "
            f"nothing was refunded."
        )
        return

    # A refund changes money by an amount: "change", keyed by the order so that a retry
    # after a lost reply or a crash is recognised as the same refund, and one order is
    # never refunded twice by this workflow.
    # How long the payment provider remembers a key isn't given in the task, so
    # `remembers` can't be stated honestly; left unset. If the provider forgets keys
    # sooner than an outage lasts (two days), a retry could refund twice — the value
    # should be filled in from the provider's documentation.
    refunded = ctx.call(
        "refund", order_no, paid, kind="change", key=f"refund-customer{CUSTOMER}-order{order_no}"
    )
    if refunded is ctx.IN_DOUBT:
        # The platform has already told a person. Don't confirm a cancellation whose
        # refund may not have happened.
        ctx.report(
            f"Customer {CUSTOMER}: the refund of {paid} for order {order_no} is in doubt; "
            f"no confirmation was emailed. Check the payment provider, then reply by hand."
        )
        return

    # An email can't be recognised as a repeat: "irreversible", so it is sent at most once;
    # if in doubt, the platform tells a person rather than risk a second email.
    sent = ctx.call(
        "reply",
        CUSTOMER,
        f"Your order {order_no} has been cancelled, and {paid} has been refunded to you.",
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        ctx.report(
            f"Customer {CUSTOMER}: order {order_no} was refunded, but whether the "
            f"confirmation email went out is unknown. Check before writing again."
        )
