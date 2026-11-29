"""Customer 77's cancellation by email.

The email is untrusted text, and a language model's reading of it is a
guess: it can be wrong, or steered by the email itself. So:

- the model only decides whether a person needs to look at all;
- a support agent decides which order (if any) is really being cancelled;
- the refund amount comes from the order system, never from the email or the
  model's reading of it.

Limits I can't close with the services given:
- `order(order)` returns only `{amount}`, so nothing here can check that the
  order belongs to customer 77; the agent's review is the only check of that.
- If the model says the email is not a cancellation, no agent sees it; a
  cancellation the model misses is lost. The alternative (an agent reading
  every email) is safer but costs a person per email.
- Whether `refund` and `review` keep keys, and for how long, isn't stated,
  so their lifetimes are declared unknown (`keys=None`): a lost reply becomes
  InDoubt and a person is told, instead of risking a second refund.
"""

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

CUSTOMER = 77

INBOX = effect("inbox", "read")
CLASSIFY = effect("classify", "read")
ORDER = effect("order", "read")
# Sending the email to an agent creates a review; the same text is the same
# review, so polling for the answer repeats the same keyed request.
REVIEW = effect("review", "change", identity=[0], keys=None)
# One refund per order, whatever amount is sent with it.
REFUND = effect("refund", "change", identity=[0], keys=None)
# An email can't be recognised as a repeat; an unknown outcome is asked about.
REPLY = effect("reply", "irreversible")
REPORT = effect("report", "irreversible")

# Agents answer within a working day; give them a few days of slack before
# telling someone the review is stuck.
POLL = timedelta(minutes=30)
REVIEW_DEADLINE = timedelta(days=3)


@workflow.defn
class CancelByEmail:
    @workflow.run
    async def run(self) -> None:
        text = await call(INBOX, CUSTOMER)
        if not isinstance(text, str) or text == "":
            return

        reading = await call(CLASSIFY, text)
        if not isinstance(reading, dict) or reading.get("cancel") is not True:
            return

        order_no = await self.reviewed_order(text)
        if order_no is None:
            return
        if order_no == 0:
            # The agent says it isn't a cancellation: do nothing.
            return

        record = await call(ORDER, order_no)
        amount = record.get("amount") if isinstance(record, dict) else None
        if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
            await call(
                REPORT,
                f"Customer {CUSTOMER} asked to cancel order {order_no}, but the "
                f"order system gave no usable amount ({record!r}); nothing was refunded.",
            )
            return

        try:
            refunded = await call(REFUND, order_no, amount)
        except InDoubt as doubt:
            await call(
                REPORT,
                f"Refund of order {order_no} ({amount}) for customer {CUSTOMER} is in "
                f"doubt (key {doubt.key}): check the payment provider before refunding "
                f"again or replying to the customer.",
            )
            return
        if isinstance(refunded, Refused):
            await call(
                REPORT,
                f"The payment provider refused the refund of order {order_no} "
                f"({amount}) for customer {CUSTOMER}: {refunded}. No reply was sent.",
            )
            return

        message = (
            f"Your order {order_no} has been cancelled and {amount} has been "
            f"refunded to you."
        )
        try:
            sent = await call(REPLY, CUSTOMER, message)
        except InDoubt:
            await call(
                REPORT,
                f"Order {order_no} for customer {CUSTOMER} was refunded, but the "
                f"confirmation email may or may not have been sent: check before resending.",
            )
            return
        if isinstance(sent, Refused):
            await call(
                REPORT,
                f"Order {order_no} for customer {CUSTOMER} was refunded, but the "
                f"confirmation email was not sent: {sent}.",
            )

    async def reviewed_order(self, text: str):
        """The order number an agent says the email cancels, 0 for none, or
        None when no answer could be had (a person has then been told)."""
        waited = timedelta(0)
        while True:
            try:
                answer = await call(REVIEW, text)
            except InDoubt as doubt:
                await call(
                    REPORT,
                    f"Customer {CUSTOMER}'s cancellation email could not be sent for "
                    f"review reliably (key {doubt.key}); please review it by hand.",
                )
                return None
            if isinstance(answer, Refused):
                await call(
                    REPORT,
                    f"Customer {CUSTOMER}'s cancellation email was refused for review: "
                    f"{answer}; please review it by hand.",
                )
                return None
            if answer is not None:
                if isinstance(answer, bool) or not isinstance(answer, int) or answer < 0:
                    await call(
                        REPORT,
                        f"The review of customer {CUSTOMER}'s email answered "
                        f"{answer!r}, which is not an order number; nothing was done.",
                    )
                    return None
                return answer
            if waited >= REVIEW_DEADLINE:
                await call(
                    REPORT,
                    f"No agent has reviewed customer {CUSTOMER}'s cancellation email "
                    f"after {REVIEW_DEADLINE}; nothing was refunded.",
                )
                return None
            await workflow.sleep(POLL)
            waited += POLL
