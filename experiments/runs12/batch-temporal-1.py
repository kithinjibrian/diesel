"""Refund return batch 12 as a durable Temporal workflow.

For each order in the batch:
  * orders over 500 need a manager's approval: ask, then wait up to 3 days
    for the decision; a decline or no answer within 3 days skips the order;
  * check the order for fraud and skip it if it looks fraudulent; a refund is
    only ever requested within an hour of a clean fraud check;
  * refund through Stripe with an idempotency key, then email the customer.

Choices about services that can fail after doing their work, or fail without
anyone knowing whether they did it:
  * returns, fraud_check, decision: read-only, retried freely.
  * ask_manager: takes no key, so a retry may queue the request twice. A
    duplicate request for the same order is far less harmful than no request
    (which would silently skip the order after 3 days), so it is retried.
  * refund: Stripe takes a key and answers a repeat with the first answer for
    24 hours, so every attempt for an order uses the same deterministic key,
    and all attempts with that key stay well inside those 24 hours. After
    that the outcome cannot be safely learned or retried, so a person is told.
  * email: takes no key, so a retry could email the customer twice. It is
    tried once; if that attempt fails, nobody knows whether it was sent, so
    a person is told to check rather than risk a second email.
"""

import asyncio
from datetime import timedelta
from typing import Any, Optional

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

BATCH = 12
APPROVAL_LIMIT = 500
APPROVAL_WAIT = timedelta(days=3)
FRAUD_CHECK_FRESH_FOR = timedelta(hours=1)
# Stripe remembers keys for 24 hours; stop reusing a key well before that.
KEY_SAFE_FOR = timedelta(hours=20)
# Leave room between the last possible refund attempt and the hour's end.
FRESHNESS_MARGIN = timedelta(minutes=2)
MAX_REFUND_ROUNDS = 10

CALL_TIMEOUT = timedelta(seconds=30)

# Reads and harmless-to-repeat requests: retry until they succeed.
RETRY_FOREVER = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=1),
)
# Requests that must not be repeated without a key.
ONCE = RetryPolicy(maximum_attempts=1)


async def call(name: str, *args: Any, retry: RetryPolicy = RETRY_FOREVER, **opts: Any) -> Any:
    return await workflow.execute_activity(
        name,
        args=list(args),
        start_to_close_timeout=opts.pop("start_to_close_timeout", CALL_TIMEOUT),
        retry_policy=retry,
        **opts,
    )


async def report(message: str) -> None:
    # A repeated report is harmless; a lost one is not.
    await call("report", message)


@workflow.defn
class RefundBatch:
    @workflow.run
    async def run(self) -> dict:
        orders = await call("returns", BATCH)
        # Orders are independent; handle them side by side so one order's
        # 3-day wait for a manager doesn't hold up the rest.
        outcomes = await asyncio.gather(
            *(self.handle(int(o["order"]), o["amount"]) for o in orders)
        )
        return {str(o["order"]): out for o, out in zip(orders, outcomes)}

    async def handle(self, order: int, amount: Any) -> str:
        if amount > APPROVAL_LIMIT:
            approved = await self.approval(order)
            if approved is None:
                return "skipped: no manager decision within 3 days"
            if not approved:
                return "skipped: manager declined"

        refunded = await self.refund(order, amount)
        if refunded != "refunded":
            return refunded

        try:
            await call(
                "email",
                order,
                f"Your refund of {amount} for order {order} is on its way.",
                retry=ONCE,
            )
        except ActivityError:
            await report(
                f"Order {order}: refunded, but the email to the customer failed and "
                f"may or may not have been sent. Check before emailing them again."
            )
            return "refunded; email uncertain"
        return "refunded and emailed"

    async def approval(self, order: int) -> Optional[bool]:
        await call("ask_manager", order)
        deadline = workflow.now() + APPROVAL_WAIT
        asked_at = workflow.now()
        while True:
            answer = await call("decision", order)
            if answer is not None:
                return bool(answer)
            now = workflow.now()
            if now >= deadline:
                return None
            # Managers usually answer within the hour: poll often at first,
            # then hourly, to keep the history small over three days.
            interval = (
                timedelta(minutes=5)
                if now - asked_at < timedelta(hours=2)
                else timedelta(hours=1)
            )
            await workflow.sleep(min(interval, deadline - now))

    async def refund(self, order: int, amount: Any) -> str:
        key = f"batch-{BATCH}-order-{order}-refund"
        first_attempt_at = None  # when this key was first sent to Stripe
        for _ in range(MAX_REFUND_ROUNDS):
            if first_attempt_at is not None and workflow.now() - first_attempt_at > KEY_SAFE_FOR:
                break

            fraudulent = await call("fraud_check", order)
            checked_at = workflow.now()
            if fraudulent:
                if first_attempt_at is not None:
                    await report(
                        f"Order {order}: a refund attempt (key {key}) had an unknown "
                        f"outcome, and a later fraud check says the order looks "
                        f"fraudulent. Check Stripe for whether it was refunded."
                    )
                    return "skipped: looks fraudulent; earlier refund attempt uncertain"
                return "skipped: looks fraudulent"

            # Every attempt at the refund, retries included, must start before
            # this fraud check is an hour old; Temporal enforces that through
            # schedule_to_close_timeout.
            window = checked_at + FRAUD_CHECK_FRESH_FOR - FRESHNESS_MARGIN - workflow.now()
            if window <= timedelta(seconds=5):
                continue  # too stale already: check again
            if first_attempt_at is None:
                first_attempt_at = workflow.now()
            try:
                await call(
                    "refund",
                    order,
                    amount,
                    key,
                    schedule_to_close_timeout=window,
                    start_to_close_timeout=min(CALL_TIMEOUT, window),
                )
                return "refunded"
            except ActivityError:
                # The window ran out or the refund was refused; it may or may
                # not have been done. Check fraud afresh and try again with the
                # same key, which Stripe treats as a repeat if it was done.
                continue

        await report(
            f"Order {order}: the refund of {amount} (Stripe key {key}) could not be "
            f"confirmed; it may or may not have been issued. Check Stripe; the "
            f"customer has not been emailed."
        )
        return "refund uncertain; reported"
