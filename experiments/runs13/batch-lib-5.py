"""Refund return batch 12: approval for large orders, a fresh fraud check, refund, email."""

import asyncio
from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

BATCH = 12
APPROVAL_LIMIT = 500
APPROVAL_WAIT = timedelta(days=3)
POLL_EVERY = timedelta(minutes=10)
FRAUD_CHECK_MAX_AGE = timedelta(hours=1)

RETURNS = effect("returns", "read")
FRAUD_CHECK = effect("fraud_check", "read")
DECISION = effect("decision", "read")
# One approval request per order. How long the managers' queue recognises a
# repeat is not given, so the lifetime is unknown: a failed attempt is InDoubt
# and handled below rather than risking a second request blindly.
ASK_MANAGER = effect("ask_manager", "change", identity=[0], keys=None)
# Stripe remembers request keys for 24 hours; one refund per order.
REFUND = effect("refund", "change", identity=[0], keys=timedelta(hours=24))
# An email can't be recognised as a repeat: if its outcome is unknown, a
# person is told rather than risking a second email.
EMAIL = effect("email", "irreversible")
# A report that may not have arrived is not worth failing the batch for; with
# "skip" an unknown outcome comes back as Refused instead of InDoubt.
REPORT = effect("report", "irreversible", doubt="skip")


async def tell(message: str) -> None:
    result = await call(REPORT, message)
    if isinstance(result, Refused):
        # Nothing more can be done from here; the workflow's log keeps it.
        workflow.logger.warning("report not delivered: %s", message)


@workflow.defn
class RefundBatch:
    @workflow.run
    async def run(self) -> None:
        orders = await call(RETURNS, BATCH)
        # Orders are independent; running them side by side keeps one order's
        # wait for a manager (up to 3 days) from holding up the rest.
        await asyncio.gather(*(self.handle(o["order"], o["amount"]) for o in orders))

    async def fraud_check(self, order) -> tuple[bool, object]:
        """Return (looks_fraudulent, time the answer was had)."""
        flagged = await call(FRAUD_CHECK, order)
        return bool(flagged), workflow.now()

    async def approved(self, order) -> bool:
        """Ask a manager and wait up to 3 days; no answer counts as declined."""
        try:
            asked = await call(ASK_MANAGER, order)
            if isinstance(asked, Refused):
                await tell(f"Order {order}: approval request refused ({asked}); order skipped.")
                return False
        except InDoubt as e:
            # The request may or may not be in the queue. Say so, and still
            # watch for a decision: if it was placed, the manager can answer.
            await tell(
                f"Order {order}: unknown whether the approval request was queued "
                f"(effect {e.effect_name}, key {e.key}); please check. Waiting for a decision anyway."
            )
        deadline = workflow.now() + APPROVAL_WAIT
        while True:
            answer = await call(DECISION, order)
            if answer is not None:
                return bool(answer)
            remaining = deadline - workflow.now()
            if remaining <= timedelta(0):
                return False
            await asyncio.sleep(min(remaining, POLL_EVERY).total_seconds())

    async def handle(self, order, amount) -> None:
        # Check before bothering a manager, so a fraudulent order is never queued.
        flagged, checked_at = await self.fraud_check(order)
        if flagged:
            await tell(f"Order {order}: fraud check flagged it; not refunded.")
            return

        if amount > APPROVAL_LIMIT:
            if not await self.approved(order):
                await tell(f"Order {order} ({amount}): not approved within 3 days or declined; skipped.")
                return

        # Never refund on a check more than an hour old: after an approval wait
        # (or a slow check) the earlier answer is stale, so check again.
        if workflow.now() - checked_at > FRAUD_CHECK_MAX_AGE:
            flagged, checked_at = await self.fraud_check(order)
            if flagged:
                await tell(f"Order {order}: fraud check flagged it; not refunded.")
                return
        # Limit: the age is checked when the refund is first sent. If its
        # retries run on, they repeat that same keyed request (Stripe answers a
        # repeat with the first answer); call gives no way to stop retrying at
        # the hour mark, so this can't be enforced on retries.

        try:
            refunded = await call(REFUND, order, amount)
        except InDoubt as e:
            await tell(
                f"Order {order}: refund of {amount} in doubt (effect {e.effect_name}, key {e.key}); "
                "please check with Stripe. Customer not emailed."
            )
            return
        if isinstance(refunded, Refused):
            await tell(f"Order {order}: refund of {amount} refused ({refunded}); customer not emailed.")
            return

        try:
            sent = await call(
                EMAIL, order, f"Your refund of {amount} for order {order} is on its way."
            )
            if isinstance(sent, Refused):
                await tell(f"Order {order}: refunded, but the email was refused ({sent}).")
        except InDoubt as e:
            await tell(
                f"Order {order}: refunded, but unknown whether the customer was emailed "
                f"(key {e.key}); please check before emailing again."
            )
