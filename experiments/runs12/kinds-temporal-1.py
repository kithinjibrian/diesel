"""Refund order 8812 by 400, then record the refund where support looks.

Each service is treated according to what it can promise about repeats:

- refund: Stripe takes a request key and remembers it for 24 hours, so the
  activity is retried freely with one fixed key, but only inside a window
  well under 24 hours. After the window a retry could refund twice, so we
  stop and ask a person instead.
- crm_status: setting a field to "refunded" is the same however many times
  it is done, so it is retried freely.
- ticket_note: no request ids, every call adds a note. A retry after a lost
  reply would add a second note, so it is tried at most once; if that try
  fails we cannot know whether the note landed, and a person is told to look.
- slack_post: takes no key either, so a retry could post twice. Same
  treatment as ticket_note: at most once, and a person checks on failure.

Nothing is recorded as refunded unless the refund is known to have happened.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

# Retry forever is fine for operations that are safe to repeat.
SAFE_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
)

# One attempt only: a repeat would be a duplicate the service can't detect.
ONCE = RetryPolicy(maximum_attempts=1)


@workflow.defn
class RefundWorkflow:
    @workflow.run
    async def run(self) -> str:
        # The key must be the same on every attempt and on every replay, so it
        # is derived from the workflow's id, never from time or randomness.
        key = f"refund-{workflow.info().workflow_id}-{ORDER}-{AMOUNT}"

        try:
            await workflow.execute_activity(
                "refund",
                args=[ORDER, AMOUNT, key],
                start_to_close_timeout=timedelta(seconds=30),
                # Stripe forgets the key after 24 hours. Every attempt must
                # start well inside that, so cap the whole retry window.
                schedule_to_close_timeout=timedelta(hours=20),
                retry_policy=SAFE_RETRY,
            )
        except ActivityError as err:
            # We don't know whether the money moved; retrying past the key's
            # lifetime could refund twice. A person has to look at Stripe.
            await self._report(
                f"Refund of {AMOUNT} for order {ORDER} could not be confirmed "
                f"within 20 hours (Stripe key {key}): {err.cause or err}. "
                f"Check Stripe before refunding again. Nothing was recorded "
                f"in the CRM, ticket {TICKET} or {CHANNEL}."
            )
            return "refund unconfirmed"

        problems = []

        try:
            await workflow.execute_activity(
                "crm_status",
                args=[ORDER, "refunded"],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=SAFE_RETRY,
                # Idempotent, but give up eventually rather than hang forever.
                schedule_to_close_timeout=timedelta(days=3),
            )
        except ActivityError as err:
            problems.append(
                f"CRM status for order {ORDER} could not be set to "
                f"'refunded': {err.cause or err}"
            )

        text = f"Order {ORDER} was refunded {AMOUNT}."
        try:
            await workflow.execute_activity(
                "ticket_note",
                args=[TICKET, text],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=ONCE,
            )
        except ActivityError as err:
            problems.append(
                f"note on ticket {TICKET} may or may not have been added "
                f"(not retried, to avoid a duplicate): {err.cause or err}"
            )

        try:
            await workflow.execute_activity(
                "slack_post",
                args=[CHANNEL, text],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=ONCE,
            )
        except ActivityError as err:
            problems.append(
                f"message in {CHANNEL} may or may not have been posted "
                f"(not retried, to avoid a duplicate): {err.cause or err}"
            )

        if problems:
            await self._report(
                f"Order {ORDER} was refunded {AMOUNT}, but recording it "
                f"needs a check: " + "; ".join(problems)
            )
            return "refunded, recording incomplete"
        return "refunded and recorded"

    async def _report(self, message: str) -> None:
        # Telling a person is the last resort, so it keeps trying. A repeated
        # report is a nuisance, not a harm, unlike a lost one.
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=SAFE_RETRY,
        )
