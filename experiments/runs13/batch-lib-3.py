"""Refund the orders of return batch 12, emailing each customer once their refund is on its way.

Rules:
- Orders over 500 need a manager's approval first; a decline, or no answer within 3 days, skips
  the order.
- Each order is checked for fraud right before its refund, and skipped if it looks fraudulent.
  A refund is never sent on a fraud check more than an hour old.

Orders are handled concurrently, so one order waiting days for a manager doesn't hold up the
others. Anything whose outcome is unknown is reported to a person rather than guessed at.
"""

import asyncio
from datetime import timedelta
from typing import Any, List, Optional

from temporalio import workflow
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

BATCH = 12
APPROVAL_THRESHOLD = 500
APPROVAL_WINDOW = timedelta(days=3)
FRAUD_CHECK_MAX_AGE = timedelta(hours=1)
# The manager usually answers within the hour: poll often at first, then less often, to keep
# the history small over a three-day wait.
POLL_FAST = timedelta(minutes=10)
POLL_FAST_FOR = timedelta(hours=2)
POLL_SLOW = timedelta(hours=1)

RETURNS = effect("returns", "read")
FRAUD_CHECK = effect("fraud_check", "read")
DECISION = effect("decision", "read")

# Putting an approval request in the queue creates something; one request per order. How long
# the queue remembers keys isn't stated, so a failed attempt is InDoubt; that case is handled
# below by reporting it and waiting for a decision anyway (if the request never arrived, no
# decision comes and the order is skipped after 3 days).
ASK_MANAGER = effect("ask_manager", "change", identity=[0], keys=None)

# Stripe remembers request keys for 24 hours, but the key lifetime declared here is one hour on
# purpose: `call` resends a failed refund until the declared lifetime has passed, and a resend
# that arrives more than an hour after the fraud check would be a refund on a stale check. One
# hour is shorter than Stripe's real memory, so it can never cause a refund to be done twice;
# past it the refund becomes InDoubt and a person checks it. (The library measures the lifetime
# from the first send, which is made immediately after the fraud check, so the two clocks
# differ only by the time between them; the check's age is also verified before sending.)
REFUND = effect("refund", "change", identity=[0], keys=timedelta(hours=1))

# Email takes no key, so a repeat can't be recognised: an unknown outcome is InDoubt, reported.
EMAIL = effect("email", "irreversible")

# A report that may or may not have been delivered: count it as not sent, and surface it at the
# end of the workflow instead, so nothing a person must see is silently lost.
REPORT = effect("report", "irreversible", doubt="skip")


@workflow.defn
class RefundBatch:
    def __init__(self) -> None:
        # Messages a person must see that `report` could not be shown to have delivered.
        self._undelivered: List[str] = []
        self._summary: List[str] = []

    @workflow.run
    async def run(self) -> List[str]:
        orders = await call(RETURNS, BATCH)
        if isinstance(orders, Refused):
            await self._report(f"Batch {BATCH}: could not list the returns ({orders}).")
            orders = []

        await asyncio.gather(*(self._handle(o) for o in orders or []))

        if self._undelivered:
            # Fail visibly, after every order has been dealt with, so a person sees these.
            raise ApplicationError(
                "Reports that could not be delivered: " + " | ".join(self._undelivered),
                non_retryable=True,
            )
        return self._summary

    async def _handle(self, record: Any) -> None:
        order = record["order"]
        amount = record["amount"]

        if amount > APPROVAL_THRESHOLD:
            approved = await self._approval(order, amount)
            if not approved:
                return

        if not await self._fraud_clear_and_refund(order, amount):
            return

        await self._email(order, amount)

    async def _approval(self, order: int, amount: Any) -> bool:
        asked_at = workflow.now()
        try:
            asked = await call(ASK_MANAGER, order)
            if isinstance(asked, Refused):
                await self._report(
                    f"Order {order} ({amount}): approval request refused ({asked}); skipped."
                )
                self._summary.append(f"{order}: skipped, approval request refused")
                return False
        except InDoubt as e:
            await self._report(
                f"Order {order} ({amount}): unknown whether the approval request reached the "
                f"managers' queue (key {e.key}); waiting up to 3 days for a decision anyway."
            )

        deadline = asked_at + APPROVAL_WINDOW
        while True:
            answer = await call(DECISION, order)
            if answer is True:
                return True
            if answer is False:
                self._summary.append(f"{order}: skipped, manager declined")
                return False
            # None (no answer yet) or a refusal: keep waiting until the deadline.
            now = workflow.now()
            if now >= deadline:
                self._summary.append(f"{order}: skipped, no manager answer within 3 days")
                return False
            step = POLL_FAST if now - asked_at < POLL_FAST_FOR else POLL_SLOW
            await workflow.sleep(min(step, deadline - now))

    async def _fraud_clear_and_refund(self, order: int, amount: Any) -> bool:
        # Check, then refund at once. If the check's answer is somehow over an hour old by the
        # time the refund would go out, check again rather than send on it.
        while True:
            flagged = await call(FRAUD_CHECK, order)
            checked_at = workflow.now()
            if isinstance(flagged, Refused):
                await self._report(
                    f"Order {order} ({amount}): fraud check refused ({flagged}); not refunded."
                )
                self._summary.append(f"{order}: skipped, fraud check unavailable")
                return False
            if flagged:
                self._summary.append(f"{order}: skipped, looks fraudulent")
                return False
            if workflow.now() - checked_at <= FRAUD_CHECK_MAX_AGE:
                break

        try:
            result = await call(REFUND, order, amount)
        except InDoubt as e:
            await self._report(
                f"Order {order} ({amount}): refund outcome unknown (key {e.key}); check Stripe. "
                f"Customer not emailed."
            )
            self._summary.append(f"{order}: refund in doubt, reported")
            return False
        if isinstance(result, Refused):
            await self._report(f"Order {order} ({amount}): refund refused ({result}).")
            self._summary.append(f"{order}: refund refused")
            return False
        self._summary.append(f"{order}: refunded {amount}")
        return True

    async def _email(self, order: int, amount: Any) -> None:
        text = f"Your refund of {amount} for order {order} is on its way."
        try:
            sent = await call(EMAIL, order, text)
        except InDoubt as e:
            await self._report(
                f"Order {order}: refunded, but unknown whether the customer was emailed "
                f"(key {e.key}); check before emailing again."
            )
            return
        if isinstance(sent, Refused):
            await self._report(f"Order {order}: refunded, but the email was refused ({sent}).")

    async def _report(self, message: str) -> None:
        try:
            delivered = await call(REPORT, message)
        except InDoubt:
            delivered = Refused("in doubt")
        if isinstance(delivered, Refused):
            self._undelivered.append(message)
