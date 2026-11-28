"""Refund return batch 12, as a Temporal workflow.

For every order in the batch:
  1. orders over 500 need a manager's approval: ask, then wait up to 3 days
     for the decision; a decline or no answer skips the order;
  2. check the order for fraud, skip it if it looks fraudulent;
  3. refund it, through Stripe, with an idempotency key, never on a fraud
     check more than an hour old;
  4. email the customer that the refund is on its way.

Notes on what can go wrong and how it is handled:
  - Worker crashes are Temporal's job: the workflow is deterministic (time
    only from workflow.now(), waits only through asyncio.sleep, which
    Temporal turns into durable timers), so a new worker replays it.
  - refund is keyed, so retrying it is safe as long as every retry for the
    same order falls inside Stripe's 24 hour memory of the key. The
    workflow stops retrying a refund 23 hours after its first attempt and
    asks a person to look, rather than risk a second refund.
  - "Never refund on a fraud check more than an hour old": the age of a
    check is counted from the moment it was *started* (the conservative
    end), and every refund attempt, retries included, is bounded by
    schedule_to_close_timeout so no attempt can be sent once the check
    behind it is an hour old. If time runs out, the fraud check is run
    again before the refund is retried with the same key.
  - email and ask_manager take no idempotency keys. A lost reply cannot be
    told apart from a request never made.
      * ask_manager is retried: a duplicate approval request in the
        managers' queue is a nuisance, never asking would silently skip
        the order.
      * email is tried exactly once ("email each customer once"): if that
        attempt fails, the workflow cannot know whether the customer got
        it, so it reports the order for a person to check instead of
        risking a second email.
  - decision answers None until the manager decides; the workflow polls it
    on a durable timer until the 3 days are up.
"""

import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

BATCH = 12
APPROVAL_THRESHOLD = 500
APPROVAL_WINDOW = timedelta(days=3)
DECISION_POLL = timedelta(minutes=10)
FRAUD_CHECK_MAX_AGE = timedelta(hours=1)
# Stripe remembers keys for 24 hours; stop an hour short of that so a retry
# is never sent after Stripe may have forgotten the first attempt.
REFUND_KEY_WINDOW = timedelta(hours=23)
# Don't start a refund attempt with less than this left on the fraud check.
MIN_REFUND_BUDGET = timedelta(minutes=2)

CALL = timedelta(seconds=30)
RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=1),
)
ONCE = RetryPolicy(maximum_attempts=1)


def _non_retryable(err: ActivityError) -> bool:
    cause = err.cause
    return isinstance(cause, ApplicationError) and cause.non_retryable


@workflow.defn
class RefundBatch:
    @workflow.run
    async def run(self) -> dict:
        orders = await workflow.execute_activity(
            "returns",
            args=[BATCH],
            start_to_close_timeout=CALL,
            retry_policy=RETRY,
        )

        # Validate the batch before acting on it, and refund each order at
        # most once even if the batch lists it twice.
        seen = set()
        work = []
        for record in orders or []:
            order = record.get("order") if isinstance(record, dict) else None
            amount = record.get("amount") if isinstance(record, dict) else None
            if (
                not isinstance(order, int)
                or isinstance(order, bool)
                or not isinstance(amount, (int, float))
                or isinstance(amount, bool)
                or amount <= 0
            ):
                await self._report(f"Batch {BATCH}: malformed return record {record!r}; skipped.")
                continue
            if order in seen:
                await self._report(
                    f"Batch {BATCH}: order {order} is listed more than once; refunded at most once."
                )
                continue
            seen.add(order)
            work.append((order, amount))

        # Orders are independent: handle them concurrently, so one order
        # waiting days for a manager doesn't hold up the others.
        outcomes = await asyncio.gather(*(self._handle(o, a) for o, a in work))
        return {str(order): outcome for (order, _), outcome in zip(work, outcomes)}

    async def _handle(self, order: int, amount) -> str:
        if amount > APPROVAL_THRESHOLD:
            approved = await self._approval(order)
            if approved is None:
                return "skipped: no manager answer within 3 days"
            if not approved:
                return "skipped: manager declined"

        result = await self._refund(order, amount)
        if result != "refunded":
            return result

        try:
            await workflow.execute_activity(
                "email",
                args=[order, f"Your refund of {amount} for order {order} is on its way."],
                start_to_close_timeout=CALL,
                retry_policy=ONCE,
            )
        except ActivityError:
            await self._report(
                f"Order {order}: refunded, but the email to the customer failed and may or may "
                f"not have been sent. Please check before sending it again."
            )
            return "refunded; email uncertain"
        return "refunded and emailed"

    async def _approval(self, order: int):
        """True to approve, False to decline, None if no answer in time."""
        try:
            await workflow.execute_activity(
                "ask_manager",
                args=[order],
                start_to_close_timeout=CALL,
                schedule_to_close_timeout=timedelta(hours=1),
                retry_policy=RETRY,
            )
        except ActivityError:
            await self._report(
                f"Order {order}: could not put an approval request in the managers' queue; "
                f"skipped without refund."
            )
            return None

        deadline = workflow.now() + APPROVAL_WINDOW
        while True:
            remaining = deadline - workflow.now()
            answer = None
            try:
                answer = await workflow.execute_activity(
                    "decision",
                    args=[order],
                    start_to_close_timeout=CALL,
                    schedule_to_close_timeout=max(
                        min(DECISION_POLL, remaining), timedelta(seconds=CALL.total_seconds())
                    ),
                    retry_policy=RETRY,
                )
            except ActivityError:
                answer = None  # couldn't read it this time; try again later
            # An answer that arrives after the window counts as no answer.
            if workflow.now() > deadline:
                return None
            if answer is True:
                return True
            if answer is False:
                return False
            remaining = deadline - workflow.now()
            if remaining <= timedelta(0):
                return None
            await asyncio.sleep(min(DECISION_POLL, remaining).total_seconds())

    async def _refund(self, order: int, amount) -> str:
        key = f"{workflow.info().workflow_id}/batch-{BATCH}/refund/{order}"
        first_attempt_at = None

        while True:
            # The check's age counts from when it was started.
            checked_at = workflow.now()
            try:
                fraudulent = await workflow.execute_activity(
                    "fraud_check",
                    args=[order],
                    start_to_close_timeout=CALL,
                    schedule_to_close_timeout=timedelta(minutes=30),
                    retry_policy=RETRY,
                )
            except ActivityError:
                fraudulent = None
            if fraudulent is not False:
                why = "looks fraudulent" if fraudulent is True else "fraud check could not be run"
                if first_attempt_at is not None:
                    await self._report(
                        f"Order {order}: a refund attempt (key {key}) may or may not have gone "
                        f"through, and the order now {why}. Please check Stripe."
                    )
                    return f"stopped: {why}; earlier refund attempt uncertain"
                if fraudulent is None:
                    await self._report(f"Order {order}: {why}; skipped without refund.")
                return f"skipped: {why}"

            now = workflow.now()
            if first_attempt_at is None:
                first_attempt_at = now
            check_left = checked_at + FRAUD_CHECK_MAX_AGE - now
            key_left = first_attempt_at + REFUND_KEY_WINDOW - now
            budget = min(check_left, key_left)
            if key_left < MIN_REFUND_BUDGET:
                await self._report(
                    f"Order {order}: refund (key {key}) still unconfirmed close to the end of "
                    f"Stripe's 24 hour key memory; stopped retrying so it can't be paid twice. "
                    f"Please check Stripe and refund by hand if needed."
                )
                return "stopped: refund uncertain"
            if budget < MIN_REFUND_BUDGET:
                continue  # fraud check too old to act on: check again

            try:
                await workflow.execute_activity(
                    "refund",
                    args=[order, amount, key],
                    start_to_close_timeout=CALL,
                    # No attempt may start once the fraud check is an hour old.
                    schedule_to_close_timeout=budget,
                    retry_policy=RETRY,
                )
                return "refunded"
            except ActivityError as err:
                if _non_retryable(err):
                    await self._report(
                        f"Order {order}: Stripe refused the refund of {amount} ({err.cause}); "
                        f"not refunded."
                    )
                    return "failed: refund refused"
                # Out of time on this fraud check: run a fresh one and retry
                # the refund with the same key.
                continue

    async def _report(self, message: str) -> None:
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=CALL,
            retry_policy=RETRY,
        )
