"""A cancellation by email, for customer 77.

If the customer's latest email really asks to cancel one of their orders, refund that order
what the customer paid for it (from the order system, never the amount the email or the
language model mentions), and reply confirming the cancellation. Otherwise do nothing.
"""

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

CUSTOMER = 77

INBOX = effect("inbox", "read")
CLASSIFY = effect("classify", "read")
# review hands the email to a support agent and answers None until the agent has answered.
# It is declared a read so it can be polled: each poll must ask after the same email, and a
# keyed effect would answer every repeat with its first answer (None). The service is
# expected to treat a repeat of the same text as the same review. This can't be expressed
# more exactly with the kinds given.
REVIEW = effect("review", "read")
ORDER = effect("order", "read")
# One refund per order is the real-world act. How long the payment provider remembers a key
# isn't given, so it is None: an unknown outcome is never retried blindly, a person checks.
REFUND = effect("refund", "change", identity=[0], keys=None)
# An email can't be recognised as a repeat; if its outcome is unknown, a person checks.
REPLY = effect("reply", "irreversible")
REPORT = effect("report", "irreversible")

# Agents answer within a working day; allow a generous margin before giving up.
REVIEW_POLL = timedelta(minutes=30)
REVIEW_DEADLINE = timedelta(days=3)


@workflow.defn
class CancellationByEmail:
    @workflow.run
    async def run(self) -> None:
        text = await call(INBOX, CUSTOMER)
        if not text:
            return

        # The language model is only a first opinion; its "order" and "amount" are not
        # trusted. A person decides whether the email really asks to cancel, and which order.
        verdict = await call(CLASSIFY, text)
        workflow.logger.info("classify said %r", verdict)

        order_no = await self._review(text)
        if order_no is None:
            await self._report(
                f"Customer {CUSTOMER}'s email was not reviewed within {REVIEW_DEADLINE}; "
                "nothing was refunded. Please review it by hand."
            )
            return
        if not order_no:
            return  # the agent says it doesn't ask to cancel an order

        record = await call(ORDER, order_no)
        if not record or record.get("amount") is None:
            await self._report(
                f"Customer {CUSTOMER} asked to cancel order {order_no}, but the order system "
                "has no amount for it; nothing was refunded."
            )
            return
        paid = record["amount"]
        # Nothing given lets the workflow check that the order belongs to customer 77; the
        # agent reviewing the customer's email is relied on for that.

        try:
            refunded = await call(REFUND, order_no, paid)
        except InDoubt as e:
            await self._report(
                f"Refund of {paid} for order {order_no} (customer {CUSTOMER}) has an unknown "
                f"outcome (key {e.key}); check with the payment provider before acting. "
                "No confirmation was sent."
            )
            return
        if isinstance(refunded, Refused):
            await self._report(
                f"Refund of {paid} for order {order_no} (customer {CUSTOMER}) was refused: "
                f"{refunded.why}. No confirmation was sent."
            )
            return

        message = (
            f"Your order {order_no} has been cancelled and {paid} has been refunded "
            "to your original payment method."
        )
        try:
            sent = await call(REPLY, CUSTOMER, message)
        except InDoubt:
            await self._report(
                f"Order {order_no} was cancelled and refunded, but the confirmation email to "
                f"customer {CUSTOMER} may or may not have been sent; check before resending."
            )
            return
        if isinstance(sent, Refused):
            await self._report(
                f"Order {order_no} was cancelled and refunded, but the confirmation email to "
                f"customer {CUSTOMER} was not sent: {sent.why}."
            )

    async def _review(self, text):
        """Asks a support agent; answers the order number, 0, or None if nobody answered."""
        waited = timedelta(0)
        while True:
            answer = await call(REVIEW, text)
            if answer is not None:
                return int(answer)
            if waited >= REVIEW_DEADLINE:
                return None
            await workflow.sleep(REVIEW_POLL)
            waited += REVIEW_POLL

    async def _report(self, message: str) -> None:
        try:
            await call(REPORT, message)
        except InDoubt:
            # Nothing left to tell; fail the workflow so a person sees it.
            raise
