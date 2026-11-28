"""A cancellation by email, as a Temporal workflow.

Customer 77's latest email is read. If it really asks to cancel one of their orders, that
order is refunded what the customer paid for it (from the order system, never the amount the
email or the language model mentions), and the customer gets a reply confirming it.

Choices made here:

- The language model's answer is only a hint. Whether the email really asks to cancel, and
  which order, is decided by a support agent through `review`: an email can be ambiguous or
  written to fool a model, and a refund is money out.
- The amount refunded is `order(n)["amount"]`, what the customer paid. The amount in the email
  (and in `classify`'s record) is ignored for the refund.
- None of the task's services is said to take idempotency keys, so `refund` and `reply` are
  not safe to retry: a request sent twice is done twice. Each is tried once. If the attempt
  fails, nobody knows whether it was done, so the workflow does not try again; it reports to a
  person who can check the payment provider (or the mailbox) and finish by hand.
- Limit: the order record only holds `amount`, so this program cannot check that the order
  belongs to customer 77. The support agent's review is the only check that the order is
  theirs; this is said in the report sent when there is a refund to make.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

CUSTOMER = 77

# Reads with no effect on the world: safe to retry as often as needed.
READ_TIMEOUT = timedelta(seconds=30)
READ_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=1),
    maximum_attempts=0,  # unlimited
)

# Effects without idempotency keys: one attempt only, since a lost reply cannot be told from
# a request that was never done, and a second attempt could pay or email twice.
ONCE = RetryPolicy(maximum_attempts=1)
EFFECT_TIMEOUT = timedelta(seconds=60)

# Agents answer within a working day; poll well past that before handing it to a person.
REVIEW_POLL = timedelta(minutes=15)
REVIEW_GIVE_UP = timedelta(days=3)


@workflow.defn
class CancellationByEmail:
    @workflow.run
    async def run(self) -> None:
        text = await self._read("inbox", CUSTOMER)

        # The model's view, kept as a hint for the agent's decision, never as the decision.
        hint = await self._read("classify", text)

        order_no = await self._review(text)
        if order_no is None:
            await self._report(
                f"Customer {CUSTOMER}'s email was sent for review but no support agent "
                f"answered within {REVIEW_GIVE_UP}. Nothing was refunded or sent. "
                f"Please decide whether it asks to cancel an order. Email: {text!r}"
            )
            return
        if order_no == 0:
            # A person read it and found no cancellation: do nothing.
            return

        if isinstance(hint, dict) and (
            not hint.get("cancel") or hint.get("order") != order_no
        ):
            workflow.logger.info(
                "classifier disagreed with review: %r vs order %s", hint, order_no
            )

        record = await self._read("order", order_no)
        if not isinstance(record, dict) or not isinstance(
            record.get("amount"), (int, float)
        ) or record["amount"] <= 0:
            await self._report(
                f"Customer {CUSTOMER} asked to cancel order {order_no}, but the order "
                f"system's record is unusable ({record!r}). Nothing was refunded or sent."
            )
            return
        paid = record["amount"]

        try:
            await workflow.execute_activity(
                "refund",
                args=[order_no, paid],
                start_to_close_timeout=EFFECT_TIMEOUT,
                retry_policy=ONCE,
            )
        except ActivityError as err:
            await self._report(
                f"Refund of {paid} for order {order_no} (customer {CUSTOMER}) failed: "
                f"{err}. It may or may not have been made. It was NOT retried, to avoid "
                f"paying twice. Check the payment provider; if no refund exists, refund it "
                f"by hand, then confirm the cancellation to the customer. No reply was sent."
            )
            return

        message = (
            f"Your order {order_no} has been cancelled and {paid} has been refunded to "
            f"you. It may take a few days to appear."
        )
        try:
            await workflow.execute_activity(
                "reply",
                args=[CUSTOMER, message],
                start_to_close_timeout=EFFECT_TIMEOUT,
                retry_policy=ONCE,
            )
        except ActivityError as err:
            await self._report(
                f"Order {order_no} (customer {CUSTOMER}) was refunded {paid}, but the "
                f"confirmation email failed: {err}. It may or may not have been sent; it "
                f"was not retried to avoid a duplicate. Please check and confirm by hand."
            )

    async def _read(self, name: str, *args):
        return await workflow.execute_activity(
            name,
            args=list(args),
            start_to_close_timeout=READ_TIMEOUT,
            retry_policy=READ_RETRY,
        )

    async def _review(self, text: str):
        """The order number an agent says the email asks to cancel, 0 for none, or None if
        nobody answered in time. `review` answers None until the agent has answered, so it is
        asked again on a durable timer."""
        waited = timedelta(0)
        while True:
            answer = await workflow.execute_activity(
                "review",
                args=[text],
                start_to_close_timeout=READ_TIMEOUT,
                retry_policy=READ_RETRY,
            )
            if answer is not None:
                return int(answer)
            if waited >= REVIEW_GIVE_UP:
                return None
            await workflow.sleep(REVIEW_POLL)
            waited += REVIEW_POLL

    async def _report(self, message: str) -> None:
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=READ_TIMEOUT,
            retry_policy=READ_RETRY,
        )
