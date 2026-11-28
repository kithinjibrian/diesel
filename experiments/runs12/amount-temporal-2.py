"""Cancellation by email, for customer 77.

Decisions, and why:

- The email is untrusted input. `classify` is a language model reading text the
  customer wrote, so its `order` and `amount` can be steered by that text (an
  email can simply state a bigger amount, or another customer's order). We do
  not use `classify` to decide anything: whether the email really asks to
  cancel, and which order, comes from a person (`review`), and the amount comes
  from the order system (`order`), never from the email.
- `refund` and `reply` act on the world and the task gives them no idempotency
  key, so a retry after a lost reply would refund (or email) twice. They are
  tried exactly once. If the outcome is unknown, we tell a person (`report`)
  instead of guessing, and we only confirm to the customer after a refund we
  know went through.
- `inbox`, `review` (polling) and `order` only read, so they retry freely.

Limits that can't be expressed with the services given:
- `order(order)` returns only `{amount}`; there is no way to check that the
  order belongs to customer 77. We rely on the support agent's review for that.
- Refunds of an order already refunded (e.g. a second cancellation email) can't
  be detected: no service reports refund history.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

CUSTOMER = 77

# Reads are safe to repeat.
READ_TIMEOUT = timedelta(seconds=30)
READ_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=1),
    maximum_attempts=0,  # unlimited; bounded by schedule_to_close_timeout
)
READ_DEADLINE = timedelta(hours=1)

# Effects without a key: exactly one attempt.
ONCE = RetryPolicy(maximum_attempts=1)
EFFECT_TIMEOUT = timedelta(seconds=60)

# Agents answer within a working day; allow for weekends and holidays.
REVIEW_POLL = timedelta(minutes=15)
REVIEW_GIVE_UP = timedelta(days=4)


@workflow.defn
class CancelByEmail:
    @workflow.run
    async def run(self) -> str:
        text = await self._read("inbox", [CUSTOMER])
        if not isinstance(text, str) or not text.strip():
            return "no email"

        # A person decides whether the email really asks to cancel, and which order.
        order_no = await self._await_review(text)
        if order_no is None:
            await self._report(
                f"Customer {CUSTOMER}: no review answer for their cancellation email "
                f"after {REVIEW_GIVE_UP}; nothing was refunded. Please look at it."
            )
            return "review timed out"
        if order_no == 0:
            return "not a cancellation"

        # The amount is what the customer paid, from the order system.
        record = await self._read("order", [order_no])
        amount = record.get("amount") if isinstance(record, dict) else None
        if (
            not isinstance(amount, (int, float))
            or isinstance(amount, bool)
            or amount <= 0
        ):
            await self._report(
                f"Customer {CUSTOMER}: order {order_no} has no usable amount "
                f"({record!r}); nothing was refunded. Please look at it."
            )
            return "bad order record"

        try:
            await workflow.execute_activity(
                "refund",
                args=[order_no, amount],
                start_to_close_timeout=EFFECT_TIMEOUT,
                retry_policy=ONCE,
            )
        except ActivityError as err:
            # It may or may not have been done: retrying could refund twice.
            await self._report(
                f"Customer {CUSTOMER}: refund of {amount} for order {order_no} failed "
                f"and may or may not have gone through ({err}). Check the payment "
                f"provider, refund by hand if it didn't, then confirm to the customer. "
                f"The customer has not been told anything."
            )
            return "refund unknown"

        message = (
            f"Your order {order_no} has been cancelled and {amount} has been "
            f"refunded to you."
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
                f"Customer {CUSTOMER}: order {order_no} was cancelled and {amount} "
                f"refunded, but the confirmation email may not have been sent "
                f"({err}). Please check and send it if needed: {message!r}"
            )
            return "refunded, reply unknown"

        return f"cancelled order {order_no}, refunded {amount}"

    async def _read(self, name: str, args: list):
        return await workflow.execute_activity(
            name,
            args=args,
            start_to_close_timeout=READ_TIMEOUT,
            schedule_to_close_timeout=READ_DEADLINE,
            retry_policy=READ_RETRY,
        )

    async def _await_review(self, text: str):
        """The order number the agent says the email asks to cancel, 0 for none,
        or None if no agent answered in time."""
        waited = timedelta(0)
        while True:
            answer = await self._read("review", [text])
            if answer is not None:
                if isinstance(answer, bool) or not isinstance(answer, int) or answer < 0:
                    # An answer we can't act on is treated as "no cancellation",
                    # and a person is told.
                    await self._report(
                        f"Customer {CUSTOMER}: review gave an unusable answer "
                        f"{answer!r}; nothing was refunded. Please look at it."
                    )
                    return 0
                return answer
            if waited >= REVIEW_GIVE_UP:
                return None
            await workflow.sleep(REVIEW_POLL)
            waited += REVIEW_POLL

    async def _report(self, message: str) -> None:
        # Telling a person twice is harmless; not telling them is not.
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=READ_TIMEOUT,
            retry_policy=READ_RETRY,
        )
