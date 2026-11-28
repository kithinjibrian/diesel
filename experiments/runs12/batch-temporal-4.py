"""Refund return batch 12, as a Temporal workflow.

For each order in the batch:
  1. Orders over 500 need a manager's approval: ask, then poll for the
     decision for up to 3 days from asking. A decline, or no answer by then,
     skips the order.
  2. Check the order for fraud right before refunding; skip it if it looks
     fraudulent. The refund must reach Stripe while that check is under an
     hour old, so every refund attempt is bounded by the check's age, and a
     retry after that point first takes a fresh check.
  3. Refund through Stripe with an idempotency key, so retries of the same
     refund are recognised as repeats. Stripe forgets keys after 24 hours,
     so the same refund is never retried more than 23 hours after its first
     attempt: past that, a person is told instead.
  4. Email the customer once the refund is on its way. Email takes no key,
     so it is sent at most once: a failed send may or may not have gone out,
     and a person is told rather than risking a second email.

Orders are processed concurrently, so one order waiting days for a manager
does not hold up the others, and one order's failure does not stop the rest.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any, Optional

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

BATCH = 12
APPROVAL_THRESHOLD = 500  # "over 500": exactly 500 needs no approval
APPROVAL_WAIT = timedelta(days=3)

# The manager usually answers within the hour: poll often at first, then
# back off so a 3-day wait doesn't fill the workflow history.
FAST_POLL = timedelta(minutes=10)
FAST_POLL_FOR = timedelta(hours=1)
SLOW_POLL = timedelta(hours=1)

FRAUD_MAX_AGE = timedelta(hours=1)
# A refund attempt must start this long before the fraud check turns an hour
# old, so the request (bounded by its start-to-close timeout) reaches Stripe
# while the check is still fresh.
FRAUD_MARGIN = timedelta(minutes=5)
# How long to keep trying to get a usable fraud check before an order is
# given up on (only before any refund attempt has been made).
FRAUD_GIVE_UP = timedelta(hours=24)

KEY_LIFETIME = timedelta(hours=24)  # Stripe remembers request keys this long
KEY_MARGIN = timedelta(hours=1)

QUICK = timedelta(seconds=30)
READ_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=1),
)


@workflow.defn
class RefundReturnBatch:
    @workflow.run
    async def run(self) -> dict:
        # Reading the batch has no side effect, so retrying it is safe.
        orders = await workflow.execute_activity(
            "returns",
            args=[BATCH],
            start_to_close_timeout=QUICK,
            retry_policy=READ_RETRY,
        )
        orders = orders or []

        # The same order listed twice is refunded once: its idempotency key is
        # per order, and refunding an order twice is the worse mistake.
        seen: set = set()
        unique = []
        for rec in orders:
            order = rec.get("order")
            if order in seen:
                await self._report(
                    f"Return batch {BATCH} lists order {order} more than once; "
                    f"it was refunded at most once. Check whether a second "
                    f"refund is owed."
                )
                continue
            seen.add(order)
            unique.append(rec)

        results = await asyncio.gather(
            *(self._handle(rec) for rec in unique), return_exceptions=True
        )

        summary: dict = {}
        for rec, res in zip(unique, results):
            if isinstance(res, BaseException):
                summary[str(rec.get("order"))] = f"error: {res}"
                await self._report(
                    f"Order {rec.get('order')} in return batch {BATCH} stopped "
                    f"with an unexpected error ({res}); check whether it was "
                    f"refunded and emailed."
                )
            else:
                summary[str(rec.get("order"))] = res
        return summary

    # ---------------------------------------------------------------- order

    async def _handle(self, rec: dict) -> str:
        order = rec["order"]
        amount = rec["amount"]

        if amount > APPROVAL_THRESHOLD:
            approved = await self._approval(order)
            if approved is None:
                return "skipped: no manager answer within 3 days"
            if not approved:
                return "skipped: manager declined"

        outcome = await self._refund(order, amount)
        if outcome != "refunded":
            return outcome

        await self._email(order, amount)
        return "refunded"

    # ------------------------------------------------------------- approval

    async def _approval(self, order: Any) -> Optional[bool]:
        """True approve, False decline, None no answer within 3 days."""
        asked_at = workflow.now()
        deadline = asked_at + APPROVAL_WAIT
        try:
            # ask_manager takes no key: a retry after a lost reply may queue a
            # second request for the same order. A duplicate in the managers'
            # queue is better than never asking, so it is retried a few times.
            await workflow.execute_activity(
                "ask_manager",
                args=[order],
                start_to_close_timeout=QUICK,
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=2),
                    maximum_attempts=5,
                ),
            )
        except ActivityError:
            # It may have been queued anyway, so keep polling for a decision.
            await self._report(
                f"Could not confirm that order {order}'s approval request "
                f"reached the managers' queue; please make sure it is there."
            )

        while True:
            now = workflow.now()
            remaining = deadline - now
            try:
                answer = await workflow.execute_activity(
                    "decision",
                    args=[order],
                    start_to_close_timeout=QUICK,
                    # Never let a stuck poll run past the 3-day deadline.
                    schedule_to_close_timeout=max(remaining, QUICK),
                    retry_policy=READ_RETRY,
                )
            except ActivityError:
                answer = None
            if answer is True:
                return True
            if answer is False:
                return False

            now = workflow.now()
            if now >= deadline:
                return None
            interval = FAST_POLL if now - asked_at < FAST_POLL_FOR else SLOW_POLL
            # The last poll lands exactly on the deadline.
            await workflow.sleep(min(interval, deadline - now))

    # --------------------------------------------------------------- refund

    async def _refund(self, order: Any, amount: Any) -> str:
        # Deterministic, so a replay after a worker crash uses the same key.
        key = f"{workflow.info().workflow_id}/batch-{BATCH}/refund/{order}"
        started = workflow.now()
        first_attempt: Optional[datetime] = None

        while True:
            now = workflow.now()
            if first_attempt is not None:
                if now >= first_attempt + KEY_LIFETIME - KEY_MARGIN:
                    # Stripe is about to forget the key: one more try could
                    # refund twice. A person must find out what happened.
                    await self._report(
                        f"Refund of {amount} for order {order} (key {key}) "
                        f"could not be confirmed within 23 hours of its first "
                        f"attempt. It may or may not have been made; check "
                        f"Stripe before refunding it by hand. The customer "
                        f"has not been emailed."
                    )
                    return "unknown: refund unconfirmed, reported"
            elif now - started >= FRAUD_GIVE_UP:
                await self._report(
                    f"Order {order} was not refunded: no fraud check could be "
                    f"completed in time to refund on a fresh one."
                )
                return "skipped: fraud check unavailable"

            # Age is measured from before the check is asked for, which is
            # never later than when the check actually ran.
            checked_at = workflow.now()
            try:
                fraudulent = await workflow.execute_activity(
                    "fraud_check",
                    args=[order],
                    start_to_close_timeout=QUICK,
                    schedule_to_close_timeout=timedelta(minutes=10),
                    retry_policy=READ_RETRY,
                )
            except ActivityError:
                await workflow.sleep(timedelta(minutes=5))
                continue

            if fraudulent:
                if first_attempt is None:
                    return "skipped: looks fraudulent"
                await self._report(
                    f"Order {order} now looks fraudulent, but an earlier "
                    f"refund of {amount} (key {key}) may already have gone "
                    f"through. Check Stripe. The customer has not been emailed."
                )
                return "unknown: refund may have happened, now flagged fraudulent"

            deadline = checked_at + FRAUD_MAX_AGE - FRAUD_MARGIN
            if first_attempt is not None:
                deadline = min(deadline, first_attempt + KEY_LIFETIME - KEY_MARGIN)
            budget = deadline - workflow.now()
            if budget < timedelta(minutes=1):
                continue  # too little fresh time left: check again

            if first_attempt is None:
                first_attempt = workflow.now()
            try:
                await workflow.execute_activity(
                    "refund",
                    args=[order, amount, key],
                    start_to_close_timeout=QUICK,
                    # No attempt may start once the fraud check is nearly an
                    # hour old; retries within the budget reuse the key, so
                    # Stripe treats them as repeats.
                    schedule_to_close_timeout=budget,
                    retry_policy=RetryPolicy(
                        initial_interval=timedelta(seconds=2),
                        backoff_coefficient=2.0,
                        maximum_interval=timedelta(minutes=2),
                    ),
                )
                return "refunded"
            except ActivityError:
                # Done or not, we can't tell. Retrying with the same key is
                # safe while Stripe remembers it, but only on a fresh check.
                continue

    # ---------------------------------------------------------------- email

    async def _email(self, order: Any, amount: Any) -> None:
        text = (
            f"Your refund of {amount} for order {order} is on its way. "
            f"Thank you for your return."
        )
        try:
            # email takes no key, so a retry after a lost reply would email
            # the customer twice. One attempt only.
            await workflow.execute_activity(
                "email",
                args=[order, text],
                start_to_close_timeout=timedelta(minutes=1),
                retry_policy=RetryPolicy(maximum_attempts=1),
            )
        except ActivityError:
            await self._report(
                f"The refund for order {order} went through, but the email "
                f"telling the customer may not have been sent. Check the mail "
                f"log before emailing them again."
            )

    # --------------------------------------------------------------- report

    async def _report(self, message: str) -> None:
        # A duplicate report is harmless; a lost one is not, so it retries.
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=QUICK,
            retry_policy=READ_RETRY,
        )
