"""Refund order 8812 by 400, then record the refund where support looks.

Order of work: the refund first; only once it is known to have happened do we
record it (CRM status, ticket note, Slack post). Anything whose outcome is
unknown is reported to a person rather than guessed at.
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
# this order", so the order alone is the identity: a replay or retry of the
# same refund reuses the same key and Stripe answers it as a repeat.
REFUND = effect("refund", "change", identity=[0], keys=timedelta(hours=24))

# Setting a status writes a value. We are not told how long (or whether) the
# CRM remembers keys, so keys=None: call never trusts an unknown lifetime and
# raises InDoubt after a failed attempt. Writing the same value again is
# harmless, though, so we retry ourselves a few times on doubt (see below).
CRM_STATUS = effect("crm_status", "set", identity=[0, 1], keys=None)

# The ticket system has no request ids: every call adds another note, so a
# repeat can't be recognised. Irreversible; on doubt, a person must check.
TICKET_NOTE = effect("ticket_note", "irreversible")

# Nothing says Slack recognises repeats; a post sent twice shows twice.
# Irreversible; on doubt, a person must check.
SLACK_POST = effect("slack_post", "irreversible")

# Telling a person something. It can't be recognised as a repeat either.
# If even this is in doubt, the InDoubt is left to fail the workflow, which is
# itself visible to an operator.
REPORT = effect("report", "irreversible")

# How many times we re-send the CRM status write after it comes back in doubt.
CRM_ATTEMPTS = 3


@workflow.defn
class RefundRecordedEverywhere:
    @workflow.run
    async def run(self) -> None:
        # 1. The refund. Nothing is recorded unless it definitely happened.
        try:
            answer = await call(REFUND, ORDER, AMOUNT)
        except InDoubt as doubt:
            await call(
                REPORT,
                f"Refund of {AMOUNT} for order {ORDER} is in doubt "
                f"(effect {doubt.effect_name}, key {doubt.key}): check Stripe "
                f"before refunding again. Nothing was recorded in the CRM, "
                f"ticket {TICKET} or {CHANNEL}.",
            )
            return
        if isinstance(answer, Refused):
            await call(
                REPORT,
                f"Refund of {AMOUNT} for order {ORDER} was refused "
                f"({answer.why if hasattr(answer, 'why') else answer}). "
                f"Nothing was recorded.",
            )
            return

        # 2. Record it. Each record is independent: a problem with one is
        # reported and does not stop the others.
        problems: list[str] = []

        await self._crm(problems)
        await self._once(
            TICKET_NOTE,
            (TICKET, f"Order {ORDER} was refunded {AMOUNT}."),
            f"the note on ticket {TICKET}",
            problems,
        )
        await self._once(
            SLACK_POST,
            (CHANNEL, f"Order {ORDER} was refunded {AMOUNT}."),
            f"the post in {CHANNEL}",
            problems,
        )

        if problems:
            await call(
                REPORT,
                f"Order {ORDER} was refunded {AMOUNT}, but: "
                + "; ".join(problems)
                + ".",
            )

    async def _crm(self, problems: list[str]) -> None:
        # A set is safe to repeat: the field ends up "refunded" however many
        # times it is written. So doubt here is answered by writing again.
        last: InDoubt | None = None
        for _ in range(CRM_ATTEMPTS):
            try:
                answer = await call(CRM_STATUS, ORDER, "refunded")
            except InDoubt as doubt:
                last = doubt
                continue
            if isinstance(answer, Refused):
                problems.append(f"the CRM refused setting the status to refunded ({answer})")
            return
        problems.append(
            f"setting the CRM status to refunded is in doubt after "
            f"{CRM_ATTEMPTS} tries (key {last.key if last else '?'}): check it"
        )

    async def _once(self, eff, args: tuple, what: str, problems: list[str]) -> None:
        # Irreversible: never re-sent by us. If its outcome is unknown, a
        # person checks whether it is there rather than risk a duplicate.
        try:
            answer = await call(eff, *args)
        except InDoubt as doubt:
            problems.append(
                f"{what} may or may not have been made (effect "
                f"{doubt.effect_name}): check it before adding it again"
            )
            return
        if isinstance(answer, Refused):
            problems.append(f"{what} was not made ({answer}): add it")
