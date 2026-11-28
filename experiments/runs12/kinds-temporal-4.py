"""Refund order 8812 by 400, then record it everywhere support looks.

Each service is a different kind of effect, and each gets the retry policy its
kind allows:

- refund: takes an idempotency key, and Stripe remembers it for 24 hours. We
  send the same key on every attempt, so retries are safe -- but only while
  Stripe still remembers the key. All retrying is therefore bounded well
  inside 24 hours (schedule_to_close_timeout). Past that, a retry could refund
  twice, so we stop and tell a person instead.
- crm_status: sets a field to a value. Doing it twice leaves the same state,
  so it is retried freely.
- ticket_note: no request ids; every call adds another note. A failed attempt
  may or may not have added the note, and a retry could add a second one.
  It is tried at most once; if that attempt fails, a person is told to check
  the ticket rather than us guessing.
- slack_post: the task gives it no idempotency key either, so a retry after a
  lost reply would post twice. Same treatment as ticket_note: at most once,
  and a person is told if the outcome is unknown.

A worker crash is handled by Temporal itself: completed activities are in the
history and are not re-run on replay. The idempotency key is derived from the
workflow id (deterministic), so a replay or retry reuses the same key.

Limit, stated on purpose: if this workflow id were started again more than 24
hours later, Stripe would have forgotten the key and the refund could happen
again. Nothing given here lets the workflow ask Stripe whether a refund
already exists, so that case can't be guarded beyond the key.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

CALL_TIMEOUT = timedelta(seconds=30)

# Stripe remembers keys for 24 hours; stop retrying well before that.
REFUND_RETRY_WINDOW = timedelta(hours=20)

RETRY_FREELY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
)

AT_MOST_ONCE = RetryPolicy(maximum_attempts=1)


@workflow.defn
class RefundWorkflow:
    @workflow.run
    async def run(self) -> None:
        # A key fixed by the workflow id: every retry and every replay sends
        # the same one, so Stripe answers a repeat with the first answer.
        refund_key = f"{workflow.info().workflow_id}:refund:{ORDER}:{AMOUNT}"

        try:
            await workflow.execute_activity(
                "refund",
                args=[ORDER, AMOUNT, refund_key],
                start_to_close_timeout=CALL_TIMEOUT,
                schedule_to_close_timeout=REFUND_RETRY_WINDOW,
                retry_policy=RETRY_FREELY,
            )
        except ActivityError:
            # We don't know whether the refund happened, and retrying past the
            # key's lifetime could refund twice. Don't record a refund that may
            # not exist; hand it to a person.
            await self._report(
                f"Refund of {AMOUNT} for order {ORDER} could not be confirmed "
                f"within {REFUND_RETRY_WINDOW} (idempotency key {refund_key}). "
                "Check Stripe before retrying; the CRM, ticket and Slack were "
                "not updated."
            )
            return

        # Setting a field is idempotent: retry until it sticks.
        await workflow.execute_activity(
            "crm_status",
            args=[ORDER, "refunded"],
            start_to_close_timeout=CALL_TIMEOUT,
            retry_policy=RETRY_FREELY,
        )

        # No request ids: one attempt only, so a lost reply can't become a
        # duplicate note.
        try:
            await workflow.execute_activity(
                "ticket_note",
                args=[TICKET, f"Order {ORDER} was refunded {AMOUNT}."],
                start_to_close_timeout=CALL_TIMEOUT,
                retry_policy=AT_MOST_ONCE,
            )
        except ActivityError:
            await self._report(
                f"Adding the refund note to support ticket {TICKET} failed and "
                "may or may not have happened. Check the ticket and add the "
                f"note \"Order {ORDER} was refunded {AMOUNT}.\" only if it is "
                "missing."
            )

        # No idempotency key for Slack either: same treatment.
        try:
            await workflow.execute_activity(
                "slack_post",
                args=[CHANNEL, f"Order {ORDER} was refunded {AMOUNT}."],
                start_to_close_timeout=CALL_TIMEOUT,
                retry_policy=AT_MOST_ONCE,
            )
        except ActivityError:
            await self._report(
                f"Posting the refund of order {ORDER} in {CHANNEL} failed and "
                "may or may not have happened. Check the channel and post it "
                "only if it is missing."
            )

    async def _report(self, message: str) -> None:
        # Telling a person is the fallback for everything else, so it is
        # retried freely; a duplicate report is harmless.
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=CALL_TIMEOUT,
            retry_policy=RETRY_FREELY,
        )
