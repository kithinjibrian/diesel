"""Refund order 8812 by 400, then record the refund where support looks.

Each service is called according to what a repeat of it does:

- refund: Stripe recognises a repeated request key for 24 hours, so the call
  carries a key fixed for this workflow and is retried freely, but only for
  well under 24 hours: a retry after Stripe forgot the key would refund twice.
- crm_status: setting a field to "refunded" twice leaves the same state, so it
  is retried freely.
- ticket_note: no request ids, every call adds a note, and a failed call may
  have added one anyway. A retry could add a duplicate note, so it is tried
  once; if that attempt fails we cannot know whether the note exists, and a
  person is asked to check ticket 55.
- slack_post: takes no key either, so the same treatment: one attempt, and a
  person is told to check #refunds if it fails.

If the refund itself cannot be confirmed, nothing is recorded as refunded and
a person is told: the money may or may not have moved.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

# Retried freely, for safe-to-repeat calls.
RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
)
# A single attempt, for calls whose repeat does the work again.
ONCE = RetryPolicy(maximum_attempts=1)


@workflow.defn
class RefundEverywhere:
    @workflow.run
    async def run(self) -> str:
        # Fixed for this workflow (and stable across replays), so every retry
        # of the refund is the same request to Stripe.
        key = f"refund-{ORDER}-{AMOUNT}-{workflow.info().workflow_id}"

        try:
            await workflow.execute_activity(
                "refund",
                args=[ORDER, AMOUNT, key],
                start_to_close_timeout=timedelta(seconds=30),
                # All retries end well inside Stripe's 24-hour key memory.
                schedule_to_close_timeout=timedelta(hours=12),
                retry_policy=RETRY,
            )
        except ActivityError:
            await self._report(
                f"Refund of {AMOUNT} for order {ORDER} could not be confirmed "
                f"after retrying for up to 12 hours (Stripe request key {key!r}). "
                "It may or may not have been made: check Stripe before doing "
                "anything. The CRM, ticket and Slack were not updated."
            )
            return "refund unconfirmed"

        problems = []

        try:
            await workflow.execute_activity(
                "crm_status",
                args=[ORDER, "refunded"],
                start_to_close_timeout=timedelta(seconds=30),
                schedule_to_close_timeout=timedelta(days=1),
                retry_policy=RETRY,
            )
        except ActivityError:
            problems.append(
                f"the CRM status of order {ORDER} could not be set to "
                "\"refunded\"; please set it"
            )

        note = f"Order {ORDER} was refunded {AMOUNT}."
        try:
            await workflow.execute_activity(
                "ticket_note",
                args=[TICKET, note],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=ONCE,
            )
        except ActivityError:
            # Not retried: the note may already be there, and every call adds
            # another one.
            problems.append(
                f"adding the note to ticket {TICKET} failed and it is unknown "
                f"whether the note was added; check ticket {TICKET} and add "
                f"{note!r} only if it is missing"
            )

        message = f"Order {ORDER} was refunded {AMOUNT}."
        try:
            await workflow.execute_activity(
                "slack_post",
                args=[CHANNEL, message],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=ONCE,
            )
        except ActivityError:
            problems.append(
                f"posting to {CHANNEL} failed and it is unknown whether the "
                f"message appeared; check {CHANNEL} and post {message!r} only "
                "if it is missing"
            )

        if problems:
            await self._report(
                f"Order {ORDER} was refunded {AMOUNT}, but: " + "; ".join(problems) + "."
            )
            return "refunded, with records to check"
        return "refunded and recorded"

    async def _report(self, message: str) -> None:
        # Telling a person is safe to repeat, and must get through.
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RETRY,
        )
