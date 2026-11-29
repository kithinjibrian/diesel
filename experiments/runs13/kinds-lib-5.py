"""Refund order 8812 by 400, then record the refund where support looks.

Each service is declared by what it really does to the world:

- refund: changes money; Stripe keys requests for 24 hours. The order is
  what makes two refunds the same act, so the key comes from it.
- crm_status: sets a field to a value. Setting "refunded" twice is harmless,
  but we are not told whether the CRM remembers keys, so its lifetime is
  unknown (None) and a failed attempt comes back InDoubt. Because the write
  is a set of the same value, re-sending after doubt is safe; we do so a few
  times, then ask a person.
- ticket_note: no request ids, every call adds a note: irreversible. An
  unknown outcome is not retried (that could add a second note); a person
  is asked to check.
- slack_post: nothing says Slack recognises repeats: irreversible, same
  handling as the note.
- report: tells a person something; irreversible. If even a report is in
  doubt, the InDoubt is left to fail the workflow, which is itself visible.
"""

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

REFUND = effect("refund", "change", identity=[0], keys=timedelta(hours=24))
CRM_STATUS = effect("crm_status", "set", identity=[0, 1], keys=None)
TICKET_NOTE = effect("ticket_note", "irreversible")
SLACK_POST = effect("slack_post", "irreversible")
REPORT = effect("report", "irreversible")

# How many times to re-send the CRM set after an unknown outcome. Re-sending
# is safe because it sets the same value; the bound keeps a broken CRM from
# looping forever.
CRM_ATTEMPTS = 5


@workflow.defn
class RefundRecordedEverywhere:
    @workflow.run
    async def run(self) -> None:
        # 1. The refund itself. Nothing is recorded unless it is known done:
        # telling support "refunded" when it may not be would be worse than
        # saying nothing.
        try:
            refunded = await call(REFUND, ORDER, AMOUNT)
        except InDoubt as doubt:
            await call(
                REPORT,
                f"Refund of {AMOUNT} for order {ORDER} is in doubt (key "
                f"{doubt.key}): check Stripe before refunding again. The CRM, "
                f"ticket {TICKET} and {CHANNEL} were not updated.",
            )
            return
        if isinstance(refunded, Refused):
            await call(
                REPORT,
                f"Refund of {AMOUNT} for order {ORDER} was refused "
                f"({refunded.why}). Nothing was recorded.",
            )
            return

        # 2. The records. Each is independent: one failing does not stop the
        # others, and each failure is reported on its own.
        await self.set_crm_status()
        await self.once(
            TICKET_NOTE,
            "ticket note",
            TICKET,
            f"Order {ORDER} was refunded {AMOUNT}.",
        )
        await self.once(
            SLACK_POST,
            f"post in {CHANNEL}",
            CHANNEL,
            f"Order {ORDER} was refunded {AMOUNT}.",
        )

    async def set_crm_status(self) -> None:
        for attempt in range(CRM_ATTEMPTS):
            try:
                answer = await call(CRM_STATUS, ORDER, "refunded")
            except InDoubt:
                # A set of the same value can be sent again without harm;
                # wait a little (durable timer) before trying once more.
                await workflow.sleep(timedelta(minutes=2 ** attempt))
                continue
            if isinstance(answer, Refused):
                await call(
                    REPORT,
                    f"Order {ORDER} was refunded {AMOUNT}, but the CRM refused "
                    f'to set its status to "refunded" ({answer.why}): set it '
                    f"by hand.",
                )
            return
        await call(
            REPORT,
            f"Order {ORDER} was refunded {AMOUNT}, but setting its CRM status "
            f'to "refunded" never got a known answer: check the CRM.',
        )

    async def once(self, which, what: str, *args) -> None:
        """Send an irreversible record once; never re-send on doubt."""
        try:
            answer = await call(which, *args)
        except InDoubt:
            await call(
                REPORT,
                f"Order {ORDER} was refunded {AMOUNT}; the {what} may or may "
                f"not have been made. Check it before adding another, so it "
                f"isn't there twice.",
            )
            return
        if isinstance(answer, Refused):
            await call(
                REPORT,
                f"Order {ORDER} was refunded {AMOUNT}, but the {what} was "
                f"refused ({answer.why}): add it by hand.",
            )
