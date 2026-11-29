"""Refund order 8812 by 400, then record the refund everywhere support looks."""

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

# Stripe remembers request keys for 24 hours. The order is what makes two
# refunds the same act: this order is refunded once.
REFUND = effect("refund", "change", identity=[0], keys=timedelta(hours=24))

# Setting a status is a set: doing it twice leaves the same value. The task
# doesn't say how long the CRM remembers keys (or whether it uses them at
# all), but a repeated set of the same value is harmless, so it is declared
# "forever" to let it be resent until it answers. Nothing else writes this
# field in this workflow, so a late repeat can't overwrite a newer value.
CRM_STATUS = effect("crm_status", "set", identity=[0, 1], keys="forever")

# The ticket system has no request ids: every call adds another note, so a
# repeat can't be recognised. An unknown outcome is left to a person.
TICKET_NOTE = effect("ticket_note", "irreversible")

# Nothing says Slack recognises repeats either, so a post is irreversible too.
SLACK_POST = effect("slack_post", "irreversible")

# Telling a person: if even that is in doubt, there is nobody left to tell,
# so the workflow fails with the InDoubt and its history shows it.
REPORT = effect("report", "irreversible")


@workflow.defn
class RefundRecorded:
    @workflow.run
    async def run(self) -> None:
        try:
            refunded = await call(REFUND, ORDER, AMOUNT)
        except InDoubt as e:
            # Stripe's key lifetime passed with no answer: the refund may or
            # may not have happened. Don't tell support it was refunded.
            await call(
                REPORT,
                f"Refund of {AMOUNT} for order {ORDER} is in doubt "
                f"({e.effect_name}, key {e.key}): check Stripe before "
                f"refunding again. CRM, ticket {TICKET} and {CHANNEL} "
                f"were not updated.",
            )
            return
        if isinstance(refunded, Refused):
            await call(
                REPORT,
                f"Refund of {AMOUNT} for order {ORDER} was refused "
                f"({refunded.why}); nothing was recorded.",
            )
            return

        status = await call(CRM_STATUS, ORDER, "refunded")
        if isinstance(status, Refused):
            await call(
                REPORT,
                f"Order {ORDER} was refunded, but the CRM refused setting "
                f'its status to "refunded" ({status.why}): set it by hand.',
            )

        note = f"Order {ORDER} was refunded {AMOUNT}."
        await self._once(TICKET_NOTE, f"ticket {TICKET}", TICKET, note)
        await self._once(SLACK_POST, f"{CHANNEL}", CHANNEL, note)

    async def _once(self, eff, where: str, target, text: str) -> None:
        """Do an irreversible step; on doubt or refusal, tell a person."""
        try:
            result = await call(eff, target, text)
        except InDoubt:
            await call(
                REPORT,
                f"Not sure whether the refund message reached {where}: "
                f"check it before adding it again, so it isn't there twice.",
            )
            return
        if isinstance(result, Refused):
            await call(
                REPORT,
                f"{where} refused the refund message ({result.why}): "
                f"add it by hand.",
            )
