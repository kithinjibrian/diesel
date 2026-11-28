"""Refund order 8812 by 400, then record the refund where support looks.

Each service is called according to what it does when a request arrives twice:

- refund: Stripe remembers request keys for 24 hours. We send a key that is
  fixed for this workflow run, so a retry after a lost reply is recognised as a
  repeat. Retries are bounded well inside the 24 hours: after that Stripe would
  forget the key and a retry could refund a second time.
- crm_status: setting a field to "refunded" is the same whether it happens once
  or twice, so it is safe to retry freely.
- ticket_note: no request ids, every call adds a note. A retry after a lost
  reply would add a duplicate note, so it is tried once. If that attempt fails
  we cannot know whether the note was added, so we ask a person to check
  rather than guess.
- slack_post: no keys either (none are offered for it), so a retry could post
  the message twice. Treated like ticket_note: one attempt, a person checks on
  failure.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

# One attempt, never retried: for services where a repeat does the work again.
ONCE = RetryPolicy(maximum_attempts=1)


@workflow.defn
class RefundRecordedEverywhere:
    @workflow.run
    async def run(self) -> str:
        # The key must be the same on every attempt and on every replay, so it
        # comes from the workflow's own identity, never from a clock or random
        # number taken outside the workflow's history.
        info = workflow.info()
        refund_key = f"refund-{ORDER}-{AMOUNT}-{info.workflow_id}"

        try:
            await workflow.execute_activity(
                "refund",
                args=[ORDER, AMOUNT, refund_key],
                start_to_close_timeout=timedelta(seconds=30),
                # Every retry must reach Stripe while it still remembers the
                # key; 23 hours leaves an hour of margin under its 24.
                schedule_to_close_timeout=timedelta(hours=23),
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=1),
                    backoff_coefficient=2.0,
                    maximum_interval=timedelta(minutes=10),
                ),
            )
        except ActivityError:
            # After the window, the key may be forgotten: trying again could
            # refund twice. Whether the refund happened is unknown, so a
            # person decides, and nothing is recorded as refunded.
            await self._report(
                f"Refund of {AMOUNT} for order {ORDER} could not be confirmed "
                f"within 23 hours (request key {refund_key}). Check Stripe "
                f"for this key before refunding again; the CRM, ticket {TICKET} "
                f"and {CHANNEL} have not been updated."
            )
            return "refund unconfirmed"

        problems = []

        # Setting a status is idempotent, so retrying is harmless.
        try:
            await workflow.execute_activity(
                "crm_status",
                args=[ORDER, "refunded"],
                start_to_close_timeout=timedelta(seconds=30),
                schedule_to_close_timeout=timedelta(days=1),
                retry_policy=RetryPolicy(maximum_interval=timedelta(minutes=10)),
            )
        except ActivityError:
            problems.append(
                f"the CRM status of order {ORDER} could not be set to "
                f'"refunded"; please set it'
            )

        try:
            await workflow.execute_activity(
                "ticket_note",
                args=[TICKET, f"Order {ORDER} was refunded {AMOUNT}."],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=ONCE,
            )
        except ActivityError:
            problems.append(
                f"the note on ticket {TICKET} may or may not have been added; "
                f"please check the ticket and add it only if it is missing"
            )

        try:
            await workflow.execute_activity(
                "slack_post",
                args=[CHANNEL, f"Order {ORDER} was refunded {AMOUNT}."],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=ONCE,
            )
        except ActivityError:
            problems.append(
                f"the message in {CHANNEL} may or may not have been posted; "
                f"please check the channel and post it only if it is missing"
            )

        if problems:
            await self._report(
                f"Order {ORDER} was refunded {AMOUNT}, but: " + "; ".join(problems) + "."
            )
            return "refunded, with records to check"
        return "refunded and recorded"

    async def _report(self, message: str) -> None:
        # Telling a person is the last resort; keep trying it. A duplicate
        # report is a nuisance, not a wrong record.
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_interval=timedelta(minutes=10)),
        )
