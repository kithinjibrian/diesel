"""Refund order 8812 by 400, then record the refund everywhere support looks.

Each service is treated according to what it does with a repeated request:

- refund: Stripe remembers request keys for 24 hours, so the refund carries a
  key that is the same on every attempt and every replay. Retrying is then
  safe, but only while Stripe still remembers the key: all retries must end
  well inside 24 hours. Past that a retry could refund twice, so we stop and
  tell a person instead.
- crm_status: setting a field to "refunded" is the same however many times it
  is done, so it is retried freely.
- ticket_note: the ticket system has no request ids, and every call adds a
  note. A call that fails may still have added the note (the reply can be
  lost), so a retry could add a second one. It is tried once; if that attempt
  fails, a person is asked to check ticket 55 and add the note if it is
  missing. Nothing we are given can read the ticket's notes, so the workflow
  cannot check for itself.
- slack_post: the task gives it no idempotency key, so a retry after a lost
  reply would post twice. Like the note, it is tried once and a person is
  told if that fails.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

# Stripe forgets a key after 24 hours. Every retry of the refund must happen
# while the key is still remembered, so retries stop well before that.
REFUND_RETRY_WINDOW = timedelta(hours=20)

REPORT_TIMEOUT = timedelta(seconds=30)


@workflow.defn
class RefundOrderWorkflow:
    @workflow.run
    async def run(self) -> str:
        # The key comes from the workflow's id, which is the same on every
        # replay and every retry, so Stripe sees every attempt as one request.
        # workflow.uuid4() would also be replay-safe, but the id also survives
        # a reset of this workflow to an earlier point.
        refund_key = f"refund-{ORDER}-{AMOUNT}-{workflow.info().workflow_id}"

        try:
            await workflow.execute_activity(
                "refund",
                args=[ORDER, AMOUNT, refund_key],
                start_to_close_timeout=timedelta(seconds=30),
                schedule_to_close_timeout=REFUND_RETRY_WINDOW,
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=1),
                    backoff_coefficient=2.0,
                    maximum_interval=timedelta(minutes=10),
                    maximum_attempts=0,  # bounded by the window above
                ),
            )
        except ActivityError as err:
            # The refund may or may not have gone through: the last attempt
            # could have been lost after Stripe did it. Recording "refunded"
            # now could be false, and retrying after the key expires could
            # refund twice, so a person has to look.
            await self._report(
                f"Refund of {AMOUNT} for order {ORDER} could not be confirmed "
                f"({err.cause or err}). It may or may not have been made. Check "
                f"Stripe for idempotency key '{refund_key}' before refunding "
                f"again. The CRM, ticket {TICKET} and {CHANNEL} were not updated."
            )
            return "refund unconfirmed; reported"

        problems: list[str] = []

        # Idempotent: setting the same status again changes nothing.
        try:
            await workflow.execute_activity(
                "crm_status",
                args=[ORDER, "refunded"],
                start_to_close_timeout=timedelta(seconds=30),
                schedule_to_close_timeout=timedelta(days=1),
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=1),
                    maximum_interval=timedelta(minutes=10),
                ),
            )
        except ActivityError:
            problems.append(
                f"the CRM status of order {ORDER} could not be set to "
                f"'refunded'; please set it"
            )

        # Not idempotent: at most one attempt, so the note is never doubled.
        try:
            await workflow.execute_activity(
                "ticket_note",
                args=[TICKET, f"Order {ORDER} was refunded {AMOUNT}."],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=1),
            )
        except ActivityError:
            problems.append(
                f"the note on ticket {TICKET} may or may not have been added; "
                f"check the ticket and add 'Order {ORDER} was refunded "
                f"{AMOUNT}.' only if it is missing"
            )

        # No key is offered, so a retry could post twice: one attempt only.
        try:
            await workflow.execute_activity(
                "slack_post",
                args=[CHANNEL, f"Order {ORDER} was refunded {AMOUNT}."],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=1),
            )
        except ActivityError:
            problems.append(
                f"the message in {CHANNEL} may or may not have been posted; "
                f"check the channel and post it only if it is missing"
            )

        if problems:
            await self._report(
                f"Order {ORDER} was refunded {AMOUNT}, but: " + "; ".join(problems) + "."
            )
            return "refunded; some records need a person"
        return "refunded and recorded"

    async def _report(self, message: str) -> None:
        # A duplicated report is harmless; a lost one leaves nobody knowing,
        # so it is retried until it gets through.
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=REPORT_TIMEOUT,
            retry_policy=RetryPolicy(maximum_interval=timedelta(minutes=10)),
        )
