"""Refund return batch 12: approve big orders, check fraud, refund, email."""

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect


BATCH = 12
APPROVAL_LIMIT = 500
APPROVAL_WAIT = timedelta(days=3)
DECISION_POLL = timedelta(minutes=5)
FRAUD_FRESHNESS = timedelta(hours=1)

RETURNS = effect("returns", "read")
FRAUD_CHECK = effect("fraud_check", "read")
DECISION = effect("decision", "read")
# Putting a request in the managers' queue creates something. One request per
# order is the same real-world act. We aren't told whether (or for how long) the
# queue remembers keys, so an unknown outcome is in doubt; we handle that below
# by still waiting for a decision.
ASK_MANAGER = effect("ask_manager", "change", identity=[0], keys=None)
# One refund per order: Stripe remembers request keys for 24 hours.
REFUND = effect("refund", "change", identity=[0], keys=timedelta(hours=24))
# Email can't be recognised as a repeat. An unknown outcome is in doubt and
# goes to a person rather than risking a second email.
EMAIL = effect("email", "irreversible")
# A message to a person. Not recognisable as a repeat; a lost report counts as
# not sent, and we try again (a duplicate report is harmless, a missing one is not).
REPORT = effect("report", "irreversible", doubt="skip")


async def tell(message: str) -> None:
    for _ in range(3):
        answer = await call(REPORT, message)
        if not isinstance(answer, Refused):
            return


@workflow.defn
class RefundBatch:
    @workflow.run
    async def run(self) -> None:
        orders = await call(RETURNS, BATCH)
        if isinstance(orders, Refused):
            await tell(f"batch {BATCH}: could not list the returns: {orders}")
            return
        for record in orders or []:
            await self.process(record["order"], record["amount"])

    async def process(self, order, amount) -> None:
        if amount > APPROVAL_LIMIT and not await self.approved(order):
            return

        # The fraud check must be at most an hour old when the refund is sent.
        # Time the check from before it was asked, and check again if it went stale.
        while True:
            checked_at = workflow.now()
            fraudulent = await call(FRAUD_CHECK, order)
            if isinstance(fraudulent, Refused):
                await tell(f"order {order}: fraud check refused ({fraudulent}); not refunded")
                return
            if fraudulent:
                return
            if workflow.now() - checked_at <= FRAUD_FRESHNESS:
                break

        # Limitation: the hour is measured to when the refund is sent; if the
        # refund's own retries run long they are still bounded by Stripe's
        # 24-hour key window, but cannot be re-gated by a new fraud check
        # without risking a second refund under a new key.
        try:
            refunded = await call(REFUND, order, amount)
        except InDoubt as doubt:
            await tell(
                f"order {order}: refund of {amount} is in doubt "
                f"(effect {doubt.effect_name}, key {doubt.key}); check Stripe. "
                "The customer has not been emailed."
            )
            return
        if isinstance(refunded, Refused):
            await tell(f"order {order}: refund of {amount} refused ({refunded})")
            return

        try:
            sent = await call(EMAIL, order, f"Your refund of {amount} for order {order} is on its way.")
        except InDoubt:
            await tell(f"order {order}: refunded, but the customer email may not have been sent; check.")
            return
        if isinstance(sent, Refused):
            await tell(f"order {order}: refunded, but the customer email was refused ({sent})")

    async def approved(self, order) -> bool:
        deadline = workflow.now() + APPROVAL_WAIT
        try:
            asked = await call(ASK_MANAGER, order)
            if isinstance(asked, Refused):
                await tell(f"order {order}: approval request refused ({asked}); skipped")
                return False
        except InDoubt:
            # The request may or may not be in the queue. Say so, and still wait
            # for a decision: if it isn't there, no answer comes and we skip.
            await tell(f"order {order}: approval request may not have reached the managers' queue; check.")

        while True:
            answer = await call(DECISION, order)
            if answer is not None and not isinstance(answer, Refused):
                return bool(answer)
            remaining = deadline - workflow.now()
            if remaining <= timedelta(0):
                return False
            await workflow.sleep(min(DECISION_POLL, remaining))
