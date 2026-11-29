"""Refund order 8812 by 400, then record the refund everywhere support looks."""

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

# Stripe remembers request keys for 24 hours. The refund of this order is
# one real-world act, so the order is its identity: a replay or retry reuses
# the same key and Stripe answers the repeat with the first answer.
REFUND = effect("refund", "change", identity=[0], keys=timedelta(hours=24))

# Setting a field to a value is safe to repeat: writing "refunded" twice
# leaves the same state as writing it once. The task doesn't say the CRM
# keeps request keys, but a repeated set needs no key to be harmless, so
# the "remember forever" behaviour holds by nature and retrying until it
# answers is correct.
CRM_STATUS = effect("crm_status", "set", identity=[0, 1], keys="forever")

# The ticket system has no request ids: every call adds another note, so a
# repeat can't be recognised. Irreversible, and an unknown outcome is asked
# about rather than resent (a duplicate note) or silently dropped.
TICKET_NOTE = effect("ticket_note", "irreversible")

# Nothing says Slack recognises repeats, so a post is treated the same way:
# never resent blindly, and a person checks when its outcome is unknown.
SLACK_POST = effect("slack_post", "irreversible")

REPORT = effect("report", "irreversible", doubt="skip")


@workflow.defn
class RefundRecorded:
    @workflow.run
    async def run(self) -> None:
        # The refund comes first: nothing is recorded as refunded unless it
        # surely happened.
        try:
            refunded = await call(REFUND, ORDER, AMOUNT)
        except InDoubt as doubt:
            await self.tell(
                f"Refund of order {ORDER} ({AMOUNT}) is in doubt "
                f"(key {doubt.key}): check Stripe before refunding again. "
                "Nothing was recorded in the CRM, ticket or Slack."
            )
            return
        if isinstance(refunded, Refused):
            await self.tell(
                f"Refund of order {ORDER} ({AMOUNT}) was refused: {refunded.why}. "
                "Nothing was recorded."
            )
            return

        problems: list[str] = []

        # The three records are independent: one failing must not stop the
        # others, so each is tried and its trouble collected for a person.
        try:
            status = await call(CRM_STATUS, ORDER, "refunded")
            if isinstance(status, Refused):
                problems.append(f"CRM refused setting order {ORDER} to refunded: {status.why}")
        except InDoubt as doubt:
            problems.append(
                f"CRM status of order {ORDER} is in doubt (key {doubt.key}): "
                "check it shows 'refunded'"
            )

        text = f"Order {ORDER} was refunded {AMOUNT}."

        try:
            note = await call(TICKET_NOTE, TICKET, text)
            if isinstance(note, Refused):
                problems.append(f"Ticket {TICKET} refused the refund note: {note.why}")
        except InDoubt:
            problems.append(
                f"The refund note on ticket {TICKET} may or may not have been "
                "added: check the ticket before adding it again"
            )

        try:
            post = await call(SLACK_POST, CHANNEL, text)
            if isinstance(post, Refused):
                problems.append(f"{CHANNEL} refused the refund message: {post.why}")
        except InDoubt:
            problems.append(
                f"The refund message in {CHANNEL} may or may not have been "
                "posted: check the channel before posting again"
            )

        for problem in problems:
            await self.tell(f"Order {ORDER} was refunded, but: {problem}")

    async def tell(self, message: str) -> None:
        # A report is a message to a person; when its outcome is unknown it
        # counts as not sent rather than failing the workflow. There is no
        # stronger channel to escalate to, which can't be expressed here.
        await call(REPORT, message)
