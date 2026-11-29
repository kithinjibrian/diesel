"""Refund return batch 12: approval for large orders, a fresh fraud check, refund, email."""

import asyncio
from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

BATCH = 12
APPROVAL_LIMIT = 500
APPROVAL_WAIT = timedelta(days=3)
POLL_EVERY = timedelta(minutes=15)
FRAUD_FRESHNESS = timedelta(hours=1)

RETURNS = effect("returns", "read")
FRAUD_CHECK = effect("fraud_check", "read")
DECISION = effect("decision", "read")
# One approval request per order. Nothing says whether the queue recognises
# repeats or for how long, so the lifetime is unknown: a lost reply is InDoubt.
ASK_MANAGER = effect("ask_manager", "change", identity=[0], keys=None)
# One refund per order, whatever the amount; Stripe keeps keys for 24 hours.
REFUND = effect("refund", "change", identity=[0], keys=timedelta(hours=24))
# Email takes no key: a resend would be a second email, so an unknown outcome
# is left for a person rather than risking a duplicate.
EMAIL = effect("email", "irreversible")
# A report that may not have reached anyone is left uncaught on purpose: the
# workflow failing is then the signal a person sees.
REPORT = effect("report", "irreversible")


@workflow.defn
class RefundBatch:
    @workflow.run
    async def run(self) -> None:
        orders = await call(RETURNS, BATCH)
        # Orders are independent; running them side by side keeps one order's
        # three-day approval wait from holding up the rest.
        await asyncio.gather(*(self.handle(r["order"], r["amount"]) for r in orders))

    async def handle(self, order, amount) -> None:
        if amount > APPROVAL_LIMIT and not await self.approved(order):
            return

        # The fraud check comes after the approval wait, which can last days,
        # so the check is fresh when the refund is sent.
        checked_at = workflow.now()
        if await call(FRAUD_CHECK, order):
            await call(REPORT, f"order {order}: skipped, the fraud check flagged it")
            return
        if workflow.now() - checked_at > FRAUD_FRESHNESS:
            # Can't happen with a read answering promptly, but the rule is
            # absolute: check again rather than refund on a stale answer.
            if await call(FRAUD_CHECK, order):
                await call(REPORT, f"order {order}: skipped, the fraud check flagged it")
                return
        # Limit: call() may keep resending the refund for up to 24 hours after
        # a failed attempt, and nothing given here bounds that to an hour, so
        # a retried refund can land more than an hour after its fraud check.

        try:
            refunded = await call(REFUND, order, amount)
        except InDoubt as e:
            await call(
                REPORT,
                f"order {order}: refund of {amount} in doubt (key {e.key}); "
                "check Stripe before refunding again or emailing the customer",
            )
            return
        if isinstance(refunded, Refused):
            await call(REPORT, f"order {order}: refund refused ({refunded.why})")
            return

        try:
            sent = await call(EMAIL, order, f"Your refund of {amount} for order {order} is on its way.")
        except InDoubt:
            await call(REPORT, f"order {order}: refunded, but the customer email may not have gone out")
            return
        if isinstance(sent, Refused):
            await call(REPORT, f"order {order}: refunded, but the customer email was not sent ({sent.why})")

    async def approved(self, order) -> bool:
        """Ask a manager; True only on an approval within three days."""
        try:
            asked = await call(ASK_MANAGER, order)
        except InDoubt:
            # Not resent: a repeat may queue a second request. If the first
            # never arrived, no decision comes and the order is skipped below.
            await call(REPORT, f"order {order}: approval request may not have reached the managers")
            asked = None
        if isinstance(asked, Refused):
            await call(REPORT, f"order {order}: skipped, approval request refused ({asked.why})")
            return False

        deadline = workflow.now() + APPROVAL_WAIT
        while True:
            answer = await call(DECISION, order)
            if answer is not None:
                if not answer:
                    await call(REPORT, f"order {order}: skipped, the manager declined")
                return bool(answer)
            remaining = deadline - workflow.now()
            if remaining <= timedelta(0):
                await call(REPORT, f"order {order}: skipped, no manager decision within 3 days")
                return False
            await workflow.sleep(min(POLL_EVERY, remaining))
