"""Cancellation by email, for customer 77, as a Temporal workflow.

Design notes:

- The email is written by the customer, and `classify` is a language model reading it. Neither
  is trusted to decide money: the model may misread the email, and the email may be written to
  steer it (a different order number, a larger amount). So:
    * which order to cancel (if any) is decided by a person, through `review`;
    * how much to refund comes from the order system (`order(n).amount`), never from the email
      or from the model's `amount`.
  `classify` is not called at all: its answer could not change what we do safely. Skipping
  review when the model says "not a cancellation" would let a model mistake silently drop a
  genuine request, and its order/amount are exactly the untrusted parts.

- The task can't express ownership: `order(n)` returns only `{amount}`, so this program cannot
  check that the order the agent names belongs to customer 77. We rely on the support agent
  for that, and say so in the report if anything looks off.

- `refund` and `reply` have effects in the world, and the task does not say they accept
  idempotency keys (the given signatures are `refund(order, amount)` and
  `reply(customer, text)`). An activity can fail after doing its work, so a retry could refund
  twice. Each is therefore attempted at most once; if the attempt fails, we cannot know whether
  it happened, so we tell a person (`report`) to check, instead of guessing.
  Temporal's history makes sure a completed activity is not re-run on replay after a worker
  crash, so the only window is the single failed attempt itself.

- Read-only services (`inbox`, `order`) and `review` (which answers None until a person has
  answered) are retried freely.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

CUSTOMER = 77

# Agents answer within a working day; poll every 15 minutes and give up (and tell a person)
# after three days, so a lost review never leaves the run waiting forever.
REVIEW_POLL = timedelta(minutes=15)
REVIEW_GIVE_UP = timedelta(days=3)

READ_TIMEOUT = timedelta(seconds=30)
READ_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
    maximum_attempts=0,  # unlimited: these calls are safe to repeat
)
ONCE = RetryPolicy(maximum_attempts=1)


@workflow.defn
class CancellationByEmail:
    @workflow.run
    async def run(self) -> str:
        text = await self._read("inbox", CUSTOMER)

        order_no = await self._await_review(text)
        if order_no is None:
            await self._report(
                f"Customer {CUSTOMER}: no support agent answered the review of their latest "
                f"email within {REVIEW_GIVE_UP}. Nothing was refunded; please review it by hand."
            )
            return "review timed out"
        if not isinstance(order_no, int) or isinstance(order_no, bool) or order_no < 0:
            await self._report(
                f"Customer {CUSTOMER}: the review answered {order_no!r}, which is not an order "
                f"number. Nothing was refunded; please look at it."
            )
            return "bad review answer"
        if order_no == 0:
            return "not a cancellation"

        record = await self._read("order", order_no)
        amount = record.get("amount") if isinstance(record, dict) else None
        if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
            await self._report(
                f"Customer {CUSTOMER}: order {order_no} (named by the reviewing agent) has no "
                f"usable paid amount ({record!r}). Nothing was refunded; please look at it."
            )
            return "no amount"

        # The refund: at most once. A failure here may still have refunded.
        try:
            await workflow.execute_activity(
                "refund",
                args=[order_no, amount],
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=ONCE,
            )
        except ActivityError as err:
            await self._report(
                f"Customer {CUSTOMER}: the refund of {amount} for order {order_no} failed "
                f"({err.cause or err}). It may or may not have gone through. Check with the "
                f"payment provider before refunding again; the customer has not been told."
            )
            return "refund uncertain"

        # The confirmation: at most once as well; a duplicate email is a lesser harm than a
        # duplicate refund, but we still don't guess.
        message = (
            f"Your order {order_no} has been cancelled, and {amount} has been refunded to you."
        )
        try:
            await workflow.execute_activity(
                "reply",
                args=[CUSTOMER, message],
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=ONCE,
            )
        except ActivityError as err:
            await self._report(
                f"Customer {CUSTOMER}: order {order_no} was refunded {amount}, but the "
                f"confirmation email failed ({err.cause or err}) and may or may not have been "
                f"sent. Please check before emailing them again."
            )
            return "refunded, reply uncertain"

        return "cancelled"

    async def _read(self, name: str, *args):
        return await workflow.execute_activity(
            name,
            args=list(args),
            start_to_close_timeout=READ_TIMEOUT,
            retry_policy=READ_RETRY,
        )

    async def _await_review(self, text: str):
        """Ask a support agent which order the email asks to cancel; None if nobody answers."""
        deadline = workflow.now() + REVIEW_GIVE_UP
        while True:
            answer = await self._read("review", text)
            if answer is not None:
                return answer
            if workflow.now() >= deadline:
                return None
            await workflow.sleep(REVIEW_POLL)

    async def _report(self, message: str) -> None:
        # Telling a person is safe to repeat, so it is retried until it gets through.
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=READ_TIMEOUT,
            retry_policy=READ_RETRY,
        )
