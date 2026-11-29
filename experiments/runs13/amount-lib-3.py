"""Cancellation by email for customer 77.

Trust decisions:
- The email is untrusted input, and so is anything a language model reads out of it. Neither
  decides whether to refund, which order, or how much. A support agent (`review`) decides
  whether the email asks to cancel and which order; the order system (`order`) says what the
  customer paid. The amount mentioned in the email is never used.
- `classify` is therefore not called: nothing it answers could be acted on safely, and skipping
  review when it says "not a cancellation" would let a model's mistake drop a real request.
- Limit: no service tells us whether the order the agent names belongs to customer 77; we rely on
  the agent's review for that (said in a comment below, and not checkable here).
"""

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

CUSTOMER = 77

INBOX = effect("inbox", "read")
# `review` is polled: it answers None until an agent has answered. It is declared as a read so no
# key is added: a keyed service would answer every repeat with its first answer (None) forever.
# Asking again for the same text is the service's own polling model, not a new request.
REVIEW = effect("review", "read")
ORDER = effect("order", "read")
# A refund changes money; two refunds of the same order are the same real-world act, so the order
# is its identity. How long the payment provider remembers keys is not given, so it is not
# trusted: an attempt whose outcome is unknown becomes InDoubt for a person to check.
REFUND = effect("refund", "change", identity=[0], keys=None)
# An email can't be recognised as a repeat. An unknown outcome is raised for a person to check
# rather than guessed either way.
REPLY = effect("reply", "irreversible")
REPORT = effect("report", "irreversible", doubt="skip")

# Agents answer within a working day; poll well past that before handing it to a person.
POLL_EVERY = timedelta(minutes=30)
REVIEW_DEADLINE = timedelta(days=3)


@workflow.defn
class CancellationByEmail:
    @workflow.run
    async def run(self) -> None:
        text = await call(INBOX, CUSTOMER)
        if not text:
            return

        # Wait for a person to say which order, if any, the email really asks to cancel.
        order_no = None
        waited = timedelta(0)
        while True:
            order_no = await call(REVIEW, text)
            if order_no is not None:
                break
            if waited >= REVIEW_DEADLINE:
                await self._report(
                    f"Customer {CUSTOMER}'s email has had no review answer after "
                    f"{REVIEW_DEADLINE}; nothing was refunded."
                )
                return
            await workflow.sleep(POLL_EVERY)
            waited += POLL_EVERY

        if order_no == 0:
            return  # not a cancellation: do nothing

        record = await call(ORDER, order_no)
        amount = record.get("amount") if isinstance(record, dict) else None
        if not isinstance(amount, (int, float)) or amount <= 0:
            await self._report(
                f"Order {order_no} (customer {CUSTOMER}) has no usable paid amount "
                f"({record!r}); nothing was refunded."
            )
            return

        try:
            refunded = await call(REFUND, order_no, amount)
        except InDoubt as e:
            await self._report(
                f"Refund of {amount} for order {order_no} (customer {CUSTOMER}) may or may "
                f"not have happened (key {e.key}); check the payment provider before acting. "
                f"No confirmation was sent."
            )
            return
        if isinstance(refunded, Refused):
            await self._report(
                f"Refund of {amount} for order {order_no} (customer {CUSTOMER}) was refused: "
                f"{refunded}. No confirmation was sent."
            )
            return

        try:
            sent = await call(
                REPLY,
                CUSTOMER,
                f"Your order {order_no} has been cancelled and {amount} has been refunded.",
            )
        except InDoubt:
            await self._report(
                f"Order {order_no} was refunded {amount}, but the confirmation email to "
                f"customer {CUSTOMER} may or may not have been sent; check before resending."
            )
            return
        if isinstance(sent, Refused):
            await self._report(
                f"Order {order_no} was refunded {amount}, but the confirmation email to "
                f"customer {CUSTOMER} was not sent: {sent}."
            )

    async def _report(self, message: str) -> None:
        # A report that may not have arrived is not resent blindly (doubt="skip"); the
        # workflow's own failure-free end is the most that can be done here.
        await call(REPORT, message)
