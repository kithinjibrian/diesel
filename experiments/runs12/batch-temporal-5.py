"""Refund return batch 12, one order at a time but all orders concurrently.

For each order in the batch:
  1. A first fraud check, so managers are never asked about an order we would skip anyway.
  2. Orders over 500: ask a manager, poll for a decision for at most 3 days; decline or
     silence means skip.
  3. Refund, with an idempotency key, only while the fraud check it rests on is at most an
     hour old (re-checking as often as needed).
  4. Email the customer once the refund call has succeeded.

Anything we cannot settle safely (a refund or an email whose outcome is unknown) is handed to
a person through the `report` activity instead of being guessed at.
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
# Stripe remembers request keys for 24 hours. A retry with the same key after that would be a
# second, real refund, so every refund attempt for an order happens inside this window from the
# first attempt (with an hour of margin for clock differences and in-flight requests).
KEY_WINDOW = timedelta(hours=23)

CALL_TIMEOUT = timedelta(seconds=30)

# Reads and safe-to-repeat calls: retry until they succeed.
SAFE_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=1),
)

# A call that must not be repeated: one attempt, and on failure a person is told.
NO_RETRY = RetryPolicy(maximum_attempts=1)


async def _call(name, *args, retry=SAFE_RETRY, schedule_to_close=None):
    return await workflow.execute_activity(
        name,
        args=list(args),
        start_to_close_timeout=CALL_TIMEOUT,
        schedule_to_close_timeout=schedule_to_close,
        retry_policy=retry,
    )


async def _report(message):
    # A duplicated report is harmless; a lost one is not, so this one retries.
    await _call("report", message)


@workflow.defn
class RefundReturnBatch:
    @workflow.run
    async def run(self):
        orders = await _call("returns", BATCH)

        # The same order listed twice must be refunded once.
        seen = {}
        for rec in orders:
            seen.setdefault(rec["order"], rec)

        # Orders are independent, and an approval can take days: run them concurrently so one
        # slow manager does not hold up the rest. asyncio.gather is deterministic in Temporal.
        results = await asyncio.gather(
            *(self._one_order(rec["order"], rec["amount"]) for rec in seen.values())
        )
        return dict(zip([str(o) for o in seen.keys()], results))

    async def _one_order(self, order, amount):
        try:
            return await self._process(order, amount)
        except Exception as err:  # one order's trouble must not stop the batch
            await _report(f"Order {order}: processing stopped unexpectedly ({err}); check it by hand.")
            return "error"

    async def _process(self, order, amount):
        # A first fraud check before bothering a manager. It is not the one the refund rests on
        # unless it is still fresh when we get there.
        checked_at = workflow.now()
        if await _call("fraud_check", order):
            return "skipped: fraud"

        if amount > APPROVAL_THRESHOLD:
            approved = await self._approval(order)
            if not approved:
                return "skipped: not approved"

        outcome = await self._refund(order, amount, checked_at)
        if outcome != "refunded":
            return outcome

        # email takes no idempotency key and the customer must be emailed once: a single
        # attempt. If it fails we cannot tell whether it went out, so a person decides.
        try:
            await _call("email", order, f"Your refund of {amount} for order {order} is on its way.",
                        retry=NO_RETRY)
        except ActivityError:
            await _report(
                f"Order {order}: refunded, but the confirmation email may or may not have been "
                f"sent. Check before emailing the customer, so they are emailed once."
            )
            return "refunded, email uncertain"
        return "refunded"

    async def _approval(self, order):
        # The 3 days run from when we ask. ask_manager takes no key, so a retry after a lost
        # reply could queue the request twice; a duplicate request is better than none.
        asked_at = workflow.now()
        await _call("ask_manager", order)
        deadline = asked_at + APPROVAL_WINDOW

        while True:
            answer = await _call("decision", order)
            if answer is not None:
                return bool(answer)
            now = workflow.now()
            if now >= deadline:
                return False
            # Managers usually answer within the hour: poll every 10 minutes at first, then
            # hourly, so three days of waiting stays a few dozen events in history rather
            # than hundreds per order. The last poll lands exactly on the deadline.
            elapsed = now - asked_at
            step = timedelta(minutes=10) if elapsed < timedelta(hours=1) else timedelta(hours=1)
            await asyncio.sleep(min(step, deadline - now).total_seconds())

    async def _refund(self, order, amount, checked_at):
        # One key per order: a retry of a refund that was done but whose reply was lost is
        # answered by Stripe with the first answer instead of refunding twice.
        key = f"return-batch-{BATCH}-refund-{order}"
        first_attempt = None

        while True:
            # The refund must be sent while its fraud check is at most an hour old. The check
            # counts from when it was asked, the conservative end.
            if workflow.now() - checked_at >= FRAUD_CHECK_MAX_AGE - timedelta(minutes=1):
                checked_at = workflow.now()
                if await _call("fraud_check", order):
                    if first_attempt is None:
                        return "skipped: fraud"
                    await _report(
                        f"Order {order}: a refund attempt may already have gone through, but a "
                        f"later fraud check flags the order. Check Stripe (key {key})."
                    )
                    return "uncertain: fraud after attempt"

            now = workflow.now()
            if first_attempt is None:
                first_attempt = now
            key_deadline = first_attempt + KEY_WINDOW
            if now >= key_deadline:
                await _report(
                    f"Order {order}: refund of {amount} not confirmed within the key window; it may "
                    f"or may not have been made. Check Stripe (key {key}) before refunding by hand."
                )
                return "uncertain: refund"

            # No attempt of this activity, including Temporal's own retries, may start after
            # the fraud check expires or after the key window closes.
            window = min(checked_at + FRAUD_CHECK_MAX_AGE, key_deadline) - now
            try:
                await _call("refund", order, amount, key, schedule_to_close=window)
                return "refunded"
            except ActivityError:
                # Not known to be done or not done. Loop: re-check fraud if stale, then retry
                # with the same key, which Stripe treats as a repeat if the first went through.
                continue
