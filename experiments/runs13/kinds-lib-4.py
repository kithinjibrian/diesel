"""Refund order 8812 by 400, then record the refund where support looks.

Order of work: the refund first. Nothing is recorded as refunded unless the
refund definitely happened. Each record (CRM, ticket, Slack) is then done on
its own: a doubt about one is reported to a person and does not stop the rest.
"""

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

# Stripe remembers request keys for 24 hours. The real-world act is "refund
# this order"; a second refund of the same order must be recognised as a
# repeat, so the order alone is the identity.
REFUND = effect("refund", "change", identity=[0], keys=timedelta(hours=24))

# Setting a field to a value. The task doesn't say whether, or for how long,
# the CRM remembers request keys, so the lifetime is declared unknown
# (None). Strictly, writing "refunded" again is harmless, but the library
# only expresses retry safety through a key lifetime, and claiming
# "forever" would be a lie about the CRM. A doubt is reported instead.
CRM_STATUS = effect("crm_status", "set", identity=[0, 1], keys=None)

# No request ids: every call adds another note, so a repeat can't be
# recognised. An unknown outcome must be checked by a person (doubt="ask").
TICKET_NOTE = effect("ticket_note", "irreversible")

# Slack posts aren't deduplicated either (the task names no request ids).
SLACK_POST = effect("slack_post", "irreversible")

# Telling a person. If even this is in doubt, InDoubt is left uncaught and
# fails the workflow, which is itself visible to the operators.
REPORT = effect("report", "irreversible")


async def tell(message: str) -> None:
    await call(REPORT, message)


@workflow.defn
class RefundRecordedEverywhere:
    @workflow.run
    async def run(self) -> None:
        # 1. The refund. Stop if it didn't happen or might not have.
        try:
            refunded = await call(REFUND, ORDER, AMOUNT)
        except InDoubt as doubt:
            await tell(
                f"Refund of {AMOUNT} for order {ORDER} is in doubt "
                f"(effect {doubt.effect_name}, key {doubt.key}): check Stripe. "
                f"Nothing was recorded as refunded."
            )
            return
        if isinstance(refunded, Refused):
            await tell(
                f"Refund of {AMOUNT} for order {ORDER} was refused "
                f"({refunded.why if hasattr(refunded, 'why') else refunded}). "
                f"Nothing was recorded as refunded."
            )
            return

        # 2. CRM status.
        try:
            answer = await call(CRM_STATUS, ORDER, "refunded")
            if isinstance(answer, Refused):
                await tell(
                    f"Order {ORDER} was refunded, but the CRM refused setting its "
                    f"status to 'refunded': set it by hand."
                )
        except InDoubt as doubt:
            await tell(
                f"Order {ORDER} was refunded, but setting its CRM status to "
                f"'refunded' is in doubt (key {doubt.key}): check the CRM and set "
                f"it if missing."
            )

        # 3. Ticket note: not repeatable, so never resent on doubt.
        note = f"Order {ORDER} was refunded ({AMOUNT})."
        try:
            answer = await call(TICKET_NOTE, TICKET, note)
            if isinstance(answer, Refused):
                await tell(
                    f"Order {ORDER} was refunded, but the note on ticket {TICKET} "
                    f"was not added: add it by hand: {note!r}"
                )
        except InDoubt:
            await tell(
                f"Order {ORDER} was refunded; the note on ticket {TICKET} may or "
                f"may not have been added. Check the ticket before adding it: "
                f"{note!r}"
            )

        # 4. Slack post: likewise not repeatable.
        message = f"Order {ORDER} was refunded ({AMOUNT})."
        try:
            answer = await call(SLACK_POST, CHANNEL, message)
            if isinstance(answer, Refused):
                await tell(
                    f"Order {ORDER} was refunded, but posting in {CHANNEL} failed: "
                    f"post by hand: {message!r}"
                )
        except InDoubt:
            await tell(
                f"Order {ORDER} was refunded; the post in {CHANNEL} may or may "
                f"not have gone out. Check the channel before posting: {message!r}"
            )
