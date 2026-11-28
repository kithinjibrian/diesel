"""Refund the orders of return batch 12, as a Temporal workflow.

For each order in the batch:
  * orders over 500 need a manager's approval: ask, then wait up to 3 days
    for the decision; a decline or no answer in time skips the order;
  * check the order for fraud, skip it if it looks fraudulent, and refund
    only while that check is less than an hour old;
  * refund through Stripe with an idempotency key, so a retried refund is
    recognised as a repeat (Stripe remembers keys for 24 hours);
  * email the customer once the refund is on its way.

Orders are handled concurrently, so one order's multi-day wait for a
manager does not hold up the rest of the batch.

Anything the workflow cannot settle by itself (a refund whose outcome is
unknown and can no longer be safely retried, an email that may or may not
have gone out) is handed to a person through the `report` activity.
"""

import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

BATCH = 12
APPROVAL_THRESHOLD = 500
APPROVAL_WINDOW = timedelta(days=3)
FRAUD_CHECK_MAX_AGE = timedelta(hours=1)
# Leave a margin so a refund never lands right at the edge of the hour.
FRESHNESS_MARGIN = timedelta(minutes=2)
# Stripe remembers request keys for 24 hours. A refund retried with the same
# key after that could be done twice, so every retry of one order's refund
# must happen well inside 24 hours of its first attempt.
KEY_SAFE_WINDOW = timedelta(hours=23)

CALL_TIMEOUT = timedelta(seconds=30)

# Reads (returns, fraud_check, decision) are safe to repeat.
READ_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=1),
)


async def report(message: str) -> None:
    await workflow.execute_activity(
        "report",
        message,
        start_to_close_timeout=CALL_TIMEOUT,
        retry_policy=READ_RETRY,
    )


def refund_key(order) -> str:
    # Stable across worker crashes, replays and reruns of this workflow, so
    # the same order is never refunded under two different keys.
    return f"return-batch-{BATCH}-refund-order-{order}"


@workflow.defn
class RefundReturnBatch:
    @workflow.run
    async def run(self) -> dict:
        orders = await workflow.execute_activity(
            "returns",
            args=[BATCH],
            start_to_close_timeout=CALL_TIMEOUT,
            retry_policy=READ_RETRY,
        )
        outcomes = await asyncio.gather(
            *(self.handle(rec["order"], rec["amount"]) for rec in orders)
        )
        return {str(rec["order"]): out for rec, out in zip(orders, outcomes)}

    async def handle(self, order, amount) -> str:
        if amount > APPROVAL_THRESHOLD:
            approved = await self.approval(order)
            if not approved:
                return "skipped: not approved"

        outcome = await self.refund_with_fresh_check(order, amount)
        if outcome != "refunded":
            return outcome

        await self.email_customer(order, amount)
        return "refunded"

    async def approval(self, order) -> bool:
        """Ask a manager and wait up to 3 days for the answer."""
        # ask_manager takes no key, so a retry after a lost reply may put a
        # second request in the queue. Both are for the same order and
        # decision(order) answers per order, so a duplicate is harmless,
        # whereas not asking at all would skip the order.
        await workflow.execute_activity(
            "ask_manager",
            args=[order],
            start_to_close_timeout=CALL_TIMEOUT,
            retry_policy=READ_RETRY,
        )
        asked_at = workflow.now()
        deadline = asked_at + APPROVAL_WINDOW

        while True:
            try:
                answer = await workflow.execute_activity(
                    "decision",
                    args=[order],
                    start_to_close_timeout=CALL_TIMEOUT,
                    schedule_to_close_timeout=timedelta(minutes=10),
                    retry_policy=READ_RETRY,
                )
            except ActivityError:
                answer = None  # couldn't read it this time; poll again
            now = workflow.now()
            if answer is not None and now <= deadline:
                return bool(answer)
            if now >= deadline:
                return False
            # Managers usually answer within the hour: poll often at first,
            # then hourly, to keep the history small over three days.
            waited = now - asked_at
            step = timedelta(minutes=5) if waited < timedelta(hours=2) else timedelta(hours=1)
            await asyncio.sleep(min(step, deadline - now).total_seconds())

    async def refund_with_fresh_check(self, order, amount) -> str:
        """Fraud-check, then refund while the check is under an hour old.

        If the refund's outcome is unknown, check again and retry with the
        same key: Stripe answers a repeat with the first answer, so the
        customer is refunded at most once, provided the retry is inside the
        key's 24 hours.
        """
        key = refund_key(order)
        first_attempt = None

        while True:
            if first_attempt is not None and workflow.now() - first_attempt > KEY_SAFE_WINDOW:
                await report(
                    f"Order {order}: refund of {amount} (key {key}) could not be "
                    "confirmed within Stripe's 24-hour key window. It may or may "
                    "not have been made; please check Stripe before acting. "
                    "The customer has not been emailed."
                )
                return "unknown: reported"

            try:
                fraudulent = await workflow.execute_activity(
                    "fraud_check",
                    args=[order],
                    start_to_close_timeout=CALL_TIMEOUT,
                    schedule_to_close_timeout=timedelta(minutes=30),
                    retry_policy=READ_RETRY,
                )
            except ActivityError:
                if first_attempt is None:
                    await report(
                        f"Order {order}: the fraud check could not be run, so the "
                        f"refund of {amount} was not made."
                    )
                    return "skipped: fraud check unavailable"
                continue
            # Time the check from when its answer arrived: the check ran no
            # later than this, so the hour is measured conservatively.
            checked_at = workflow.now()

            if fraudulent:
                if first_attempt is None:
                    return "skipped: looks fraudulent"
                await report(
                    f"Order {order}: a refund of {amount} (key {key}) was attempted "
                    "with an unknown outcome, and a later fraud check now says the "
                    "order looks fraudulent. Please check Stripe and decide."
                )
                return "unknown: reported"

            remaining = checked_at + FRAUD_CHECK_MAX_AGE - FRESHNESS_MARGIN - workflow.now()
            if remaining <= timedelta(0):
                continue

            if first_attempt is None:
                first_attempt = workflow.now()
            try:
                # schedule_to_close bounds every retry by the check's freshness:
                # no attempt can reach Stripe more than an hour after the check.
                await workflow.execute_activity(
                    "refund",
                    args=[order, amount, key],
                    start_to_close_timeout=min(CALL_TIMEOUT, remaining),
                    schedule_to_close_timeout=remaining,
                    retry_policy=RetryPolicy(
                        initial_interval=timedelta(seconds=1),
                        backoff_coefficient=2.0,
                        maximum_interval=timedelta(minutes=1),
                    ),
                )
                return "refunded"
            except ActivityError:
                # Out of fresh time with the outcome unknown: check again and
                # retry under the same key.
                continue

    async def email_customer(self, order, amount) -> None:
        # email takes no idempotency key: a retry after a lost reply would
        # email the customer twice. Send once; if the outcome is unknown,
        # hand it to a person instead of risking a duplicate.
        try:
            await workflow.execute_activity(
                "email",
                args=[
                    order,
                    f"Your refund of {amount} for order {order} is on its way.",
                ],
                start_to_close_timeout=CALL_TIMEOUT,
                retry_policy=RetryPolicy(maximum_attempts=1),
            )
        except ActivityError:
            await report(
                f"Order {order}: refund of {amount} was made, but the email to the "
                "customer may not have been sent. Please check and resend if needed."
            )
