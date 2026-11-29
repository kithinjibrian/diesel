"""Refund return batch 12: approve big orders, check fraud, refund, email."""

import asyncio
from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

BATCH = 12
APPROVAL_LIMIT = 500
APPROVAL_WAIT = timedelta(days=3)
POLL_EVERY = timedelta(minutes=10)
# A refund must never go out on a fraud check more than an hour old.
FRAUD_FRESH = timedelta(hours=1)

RETURNS = effect("returns", "read")
FRAUD_CHECK = effect("fraud_check", "read")
DECISION = effect("decision", "read")

# Asking twice for the same order is the same request; nothing says the
# queue recognises repeats or for how long, so the lifetime is unknown and a
# lost reply is in doubt rather than resent.
ASK_MANAGER = effect("ask_manager", "change", identity=[0], keys=None)

# Stripe remembers keys for 24 hours, but call would keep resending for up
# to that long, and every resend is a refund made on the same fraud check.
# Declaring a lifetime shorter than the hour of fraud-check freshness stops
# the resends while the check is still fresh (a shorter declared lifetime is
# safe: Stripe still recognises the key). After that the outcome is in doubt
# and a person is told. The margin covers the time between the check and the
# first attempt.
REFUND = effect("refund", "change", identity=[0], keys=timedelta(minutes=50))

# An email can't be recognised as a repeat: if its outcome is unknown, a
# person is told rather than the customer being emailed twice.
EMAIL = effect("email", "irreversible")

# Telling a person something: a lost report is skipped rather than failing
# the whole batch.
REPORT = effect("report", "irreversible", doubt="skip")


@workflow.defn
class RefundBatch:
    @workflow.run
    async def run(self) -> None:
        orders = await call(RETURNS, BATCH)
        if isinstance(orders, Refused):
            await self.report(f"Return batch {BATCH}: could not list the orders ({orders}).")
            return
        # Orders are independent, so a three-day wait for one manager does
        # not hold up the others.
        await asyncio.gather(*(self.handle(o["order"], o["amount"]) for o in orders or []))

    async def handle(self, order, amount) -> None:
        if amount > APPROVAL_LIMIT and not await self.approved(order):
            return

        # Checked after approval, right before the refund, so the check is
        # fresh whatever the wait for the manager was.
        looks_fraudulent = await call(FRAUD_CHECK, order)
        checked_at = workflow.now()
        if isinstance(looks_fraudulent, Refused):
            await self.report(f"Order {order}: fraud check refused ({looks_fraudulent}); not refunded.")
            return
        if looks_fraudulent:
            return
        if workflow.now() - checked_at > FRAUD_FRESH:
            await self.report(f"Order {order}: fraud check went stale; not refunded.")
            return

        try:
            refunded = await call(REFUND, order, amount)
        except InDoubt as doubt:
            await self.report(
                f"Order {order}: refund of {amount} in doubt (effect {doubt.effect_name}, "
                f"key {doubt.key}); check Stripe. Customer not emailed."
            )
            return
        if isinstance(refunded, Refused):
            await self.report(f"Order {order}: refund of {amount} refused ({refunded}).")
            return

        try:
            sent = await call(EMAIL, order, f"Your refund of {amount} for order {order} is on its way.")
        except InDoubt as doubt:
            await self.report(
                f"Order {order}: refunded, but the customer email may not have been sent "
                f"(effect {doubt.effect_name}); check before resending."
            )
            return
        if isinstance(sent, Refused):
            await self.report(f"Order {order}: refunded, but the customer email was refused ({sent}).")

    async def approved(self, order) -> bool:
        """Ask the manager, then wait up to three days for a decision.

        A decline, or no answer in three days, means skip the order."""
        try:
            asked = await call(ASK_MANAGER, order)
        except InDoubt as doubt:
            # The request may or may not be in the queue. Waiting for a
            # decision is still right: if it isn't there, the wait times out
            # and the order is skipped, which is what no answer means.
            await self.report(
                f"Order {order}: approval request may not have reached the managers "
                f"(key {doubt.key}); please check the queue."
            )
            asked = None
        if isinstance(asked, Refused):
            await self.report(f"Order {order}: approval request refused ({asked}); skipped.")
            return False

        deadline = workflow.now() + APPROVAL_WAIT
        while True:
            answer = await call(DECISION, order)
            if answer is True:
                return True
            if answer is False or isinstance(answer, Refused):
                return False
            remaining = deadline - workflow.now()
            if remaining <= timedelta(0):
                return False
            await workflow.sleep(min(POLL_EVERY, remaining))

    async def report(self, message: str) -> None:
        await call(REPORT, message)
