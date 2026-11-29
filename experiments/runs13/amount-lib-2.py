"""A cancellation by email: customer 77's latest email, if it really asks to
cancel one of their orders, gets that order refunded what the customer paid
and a reply confirming the cancellation. Otherwise nothing is done.

Choices made, and why:

- Whether the email "really" asks to cancel, and which order, is decided by a
  support agent (`review`), not by the language model (`classify`). Money
  moves on the answer, and a model's reading of free text (which a customer
  wrote, and could word to mislead it) is not enough to authorise a refund.
  Because the agent's answer decides every case, `classify` would add nothing
  that is acted on, so it is not called. Using it as a gate (only review what
  it flags) would let a missed cancellation go unanswered.
- The refund amount is what the order system says the customer paid
  (`order(n)["amount"]`), never the amount the email mentions.
- The confirmation is only sent once the refund is known to be done. If the
  refund is refused or its outcome is unknown, a person is told instead and
  the customer is not told their order was cancelled.

Limits that can't be expressed with the services given:

- Nothing says which customer an order belongs to (`order` answers only the
  amount), so the workflow can't check the order the agent names is customer
  77's; it relies on the agent having checked.
- No service's key lifetime is given, so refund and review are declared with
  `keys=None`: a failed attempt is never blindly resent, it becomes InDoubt
  and a person is asked to check.
"""

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect


CUSTOMER = 77

# Reads: change nothing, so they are safely asked again until they answer.
INBOX = effect("inbox", "read")
ORDER = effect("order", "read")

# Sending the email to an agent creates a review task. The same text is the
# same review, so polling for the answer repeats one request, not many.
REVIEW = effect("review", "change", identity=[0], keys=None)

# Refunding an order is one real-world act per order: a second refund of the
# same order is a repeat, never a new refund.
REFUND = effect("refund", "change", identity=[0], keys=None)

# An email can't be recognised as a repeat once sent. If its outcome is
# unknown, a person is asked rather than risking a second email.
REPLY = effect("reply", "irreversible", doubt="ask")

# Telling a person something they must look at.
REPORT = effect("report", "irreversible", doubt="ask")

# Agents answer within a working day; allow for a weekend in between before
# deciding nobody is going to answer.
REVIEW_POLL = timedelta(minutes=30)
REVIEW_DEADLINE = timedelta(days=4)


def _order_number(answer) -> int:
    """The agent's answer as an order number; 0 means not a cancellation."""
    if isinstance(answer, bool):
        return 0
    if isinstance(answer, int):
        return answer
    if isinstance(answer, str) and answer.strip().isdigit():
        return int(answer.strip())
    return -1


@workflow.defn
class CancellationByEmail:
    @workflow.run
    async def run(self) -> None:
        text = await call(INBOX, CUSTOMER)
        if not text:
            return

        # Ask an agent which order, if any, the email really asks to cancel,
        # and wait for their answer (None until they give one).
        try:
            answer = None
            waited = timedelta(0)
            while True:
                answer = await call(REVIEW, text)
                if answer is not None:
                    break
                if waited >= REVIEW_DEADLINE:
                    await call(
                        REPORT,
                        f"Customer {CUSTOMER}'s email has waited {REVIEW_DEADLINE} "
                        "for a support agent's review with no answer; nothing was "
                        "refunded. Please review it by hand.",
                    )
                    return
                await workflow.sleep(REVIEW_POLL)
                waited += REVIEW_POLL
        except InDoubt as e:
            await call(
                REPORT,
                f"Could not tell whether customer {CUSTOMER}'s email reached a "
                f"support agent for review (key {e.key}); nothing was refunded. "
                "Please check and review it by hand.",
            )
            return
        if isinstance(answer, Refused):
            await call(
                REPORT,
                f"Customer {CUSTOMER}'s email could not be sent for review "
                f"({answer}); nothing was refunded. Please review it by hand.",
            )
            return

        order_number = _order_number(answer)
        if order_number == 0:
            # The agent says it does not ask to cancel an order: do nothing.
            return
        if order_number < 0:
            await call(
                REPORT,
                f"A support agent's review of customer {CUSTOMER}'s email gave "
                f"{answer!r}, which is not an order number; nothing was refunded.",
            )
            return

        # Refund what the customer paid, from the order system.
        record = await call(ORDER, order_number)
        amount = record.get("amount") if isinstance(record, dict) else None
        if amount is None or isinstance(amount, bool) or amount <= 0:
            await call(
                REPORT,
                f"Order {order_number} (customer {CUSTOMER} asked to cancel it) "
                f"has no amount paid to refund ({record!r}); nothing was refunded.",
            )
            return

        try:
            refunded = await call(REFUND, order_number, amount)
        except InDoubt as e:
            await call(
                REPORT,
                f"The refund of {amount} for order {order_number} (customer "
                f"{CUSTOMER}) may or may not have gone through (key {e.key}). "
                "Please check with the payment provider; the customer has not "
                "been told.",
            )
            return
        if isinstance(refunded, Refused):
            await call(
                REPORT,
                f"The refund of {amount} for order {order_number} (customer "
                f"{CUSTOMER}) was refused ({refunded}); the customer has not been "
                "told. Please follow up.",
            )
            return

        message = (
            f"Your order {order_number} has been cancelled, and {amount} has been "
            "refunded to you."
        )
        try:
            sent = await call(REPLY, CUSTOMER, message)
        except InDoubt as e:
            await call(
                REPORT,
                f"Order {order_number} was cancelled and refunded {amount}, but it "
                f"is unknown whether the confirmation reached customer {CUSTOMER} "
                f"(key {e.key}). Please check before sending it again.",
            )
            return
        if isinstance(sent, Refused):
            await call(
                REPORT,
                f"Order {order_number} was cancelled and refunded {amount}, but "
                f"the confirmation to customer {CUSTOMER} was refused ({sent}). "
                "Please let them know.",
            )
