"""Cancellation by email, as a Temporal workflow.

Customer 77 emailed support. If the latest email really asks to cancel one of
their orders, refund that order what the customer paid for it (from the order
system, never from the email) and reply confirming. Otherwise, do nothing.

Choices:

- Whether the email "really" asks to cancel, and which order, is decided by a
  support agent (`review`), not by the language model (`classify`). The email
  is text written by someone outside, and the model reading it can be talked
  into anything, so the model's answer is only used as a hint in the report to
  a person if things go wrong; it never moves money.
- The amount refunded comes from `order(n)["amount"]`, what the customer paid.
  The amount mentioned in the email (or extracted by the model) is ignored.
- `refund` moves money and is not known to accept an idempotency key (the task
  does not say which services take one, and passing an extra argument to one
  that doesn't would fail the call). So it is attempted exactly once: Temporal
  must not retry it, because a retry after "done but reply lost" would refund
  twice. If that one attempt fails, nobody knows whether the money went out,
  so a person is told to check rather than the workflow guessing.
- `reply` sends an email; a retry after a lost reply would send a duplicate.
  A duplicate confirmation is far less harmful than none, so it is retried a
  few times.
- Reads (`inbox`, `order`, `classify`) are safe to retry.

Limits that can't be expressed with what is given:

- The order record has only `amount`, so there is no way to check that the
  order the agent names belongs to customer 77. The agent's judgement is
  trusted for that.
- It isn't stated whether each call to `review` sends the email to an agent
  again, or only asks for the answer. The workflow polls `review` with the same
  text, a few times an hour, and assumes a repeat call doesn't start a new
  review. If it did, the agent would see the same email again.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

CUSTOMER = 77

READ_TIMEOUT = timedelta(seconds=30)
READ_RETRY = RetryPolicy(maximum_attempts=10)

# Polling for the agent's answer: they answer within a working day, so allow
# several calendar days (weekends, holidays) before telling a person.
REVIEW_POLL = timedelta(minutes=20)
REVIEW_DEADLINE = timedelta(days=4)


@workflow.defn
class CancellationByEmail:
    @workflow.run
    async def run(self) -> str:
        # Read the email once. Temporal records the answer in history, so a
        # replay after a crash sees the same email even if a newer one arrives.
        text = await workflow.execute_activity(
            "inbox",
            args=[CUSTOMER],
            start_to_close_timeout=READ_TIMEOUT,
            retry_policy=READ_RETRY,
        )
        if not isinstance(text, str) or not text.strip():
            return "no email"

        # The model's reading, kept only as context for a person. It never
        # decides whether to refund, which order, or how much.
        hint = None
        try:
            hint = await workflow.execute_activity(
                "classify",
                args=[text],
                start_to_close_timeout=timedelta(seconds=60),
                retry_policy=RetryPolicy(maximum_attempts=3),
            )
        except Exception:
            hint = None

        # A person decides. Poll until they answer, waiting in durable timers.
        order_no = await self._ask_agent(text, hint)
        if order_no is None:
            return "no answer from support"
        if order_no == 0:
            return "not a cancellation"

        record = await workflow.execute_activity(
            "order",
            args=[order_no],
            start_to_close_timeout=READ_TIMEOUT,
            retry_policy=READ_RETRY,
        )
        amount = record.get("amount") if isinstance(record, dict) else None
        if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
            await self._report(
                f"Customer {CUSTOMER} asked to cancel order {order_no}, but the "
                f"order system gave no usable amount ({record!r}). Nothing was "
                f"refunded and the customer was not replied to."
            )
            return "bad order record"

        # Exactly one attempt: a retry could refund twice.
        try:
            await workflow.execute_activity(
                "refund",
                args=[order_no, amount],
                start_to_close_timeout=timedelta(seconds=60),
                retry_policy=RetryPolicy(maximum_attempts=1),
            )
        except Exception as err:
            await self._report(
                f"Refund of {amount} for order {order_no} (customer {CUSTOMER}) "
                f"failed or was lost: {err}. It may or may not have been made. "
                f"Check with the payment provider before refunding again, and "
                f"reply to the customer once it is settled."
            )
            return "refund unknown"

        try:
            await workflow.execute_activity(
                "reply",
                args=[
                    CUSTOMER,
                    f"Your order {order_no} has been cancelled and {amount} "
                    f"has been refunded to you.",
                ],
                start_to_close_timeout=READ_TIMEOUT,
                retry_policy=RetryPolicy(maximum_attempts=5),
            )
        except Exception as err:
            await self._report(
                f"Order {order_no} (customer {CUSTOMER}) was refunded {amount}, "
                f"but the confirmation email could not be sent: {err}. Please "
                f"confirm the cancellation to the customer."
            )
            return "refunded, reply not sent"

        return f"cancelled order {order_no}, refunded {amount}"

    async def _ask_agent(self, text: str, hint) -> int | None:
        """The order the agent says the email asks to cancel, 0 for none, or
        None if no agent answered in time (a person is then told)."""
        deadline = workflow.now() + REVIEW_DEADLINE
        while True:
            try:
                answer = await workflow.execute_activity(
                    "review",
                    args=[text],
                    start_to_close_timeout=timedelta(seconds=60),
                    retry_policy=READ_RETRY,
                )
            except Exception:
                answer = None
            if answer is not None:
                if isinstance(answer, bool) or not isinstance(answer, int) or answer < 0:
                    await self._report(
                        f"Support's answer for customer {CUSTOMER}'s email was "
                        f"not an order number ({answer!r}). Nothing was done."
                    )
                    return None
                return answer
            if workflow.now() >= deadline:
                await self._report(
                    f"No support agent has reviewed customer {CUSTOMER}'s email "
                    f"after {REVIEW_DEADLINE}. The model read it as {hint!r}. "
                    f"Nothing was refunded; please review it by hand."
                )
                return None
            await workflow.sleep(REVIEW_POLL)

    async def _report(self, message: str) -> None:
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=READ_TIMEOUT,
            retry_policy=READ_RETRY,
        )
