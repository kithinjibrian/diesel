"""Customer 77 reaches gold: set tier, award points, open a case, book a call, email.

How each step is made safe against crashes, lost replies and unknown outcomes:

- The workflow's own steps are replayed from history by Temporal, so a worker crash never
  re-sends a request whose result is already recorded.
- set_tier(77, "gold") sets a value: doing it twice leaves the same state, so it is retried.
- award(77, 500) takes request keys, kept for good: it is sent with a key derived from the
  workflow id, so every retry (and any replay) is recognised as a repeat and the points are
  added once. It is retried until it succeeds.
- open_case, book_call and email take no keys, and nothing we are given lets us ask whether a
  failed attempt actually happened. Retrying could open two cases, book two calls or send two
  emails. They are therefore tried at most once; if an attempt fails, the outcome is unknown
  and a person is told (via `report`) to check and, if needed, do it by hand. This cannot be
  made exactly-once with the services as given: the best available is at-most-once plus a
  report.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

CUSTOMER = 77
POINTS = 500

# Safe to repeat: retried with backoff for up to a day before a person is told.
RETRY_SAFE = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=10),
)

# Not safe to repeat: a second attempt might do the thing twice.
AT_MOST_ONCE = RetryPolicy(maximum_attempts=1)


@workflow.defn
class UpgradeToGold:
    @workflow.run
    async def run(self) -> dict:
        outcome: dict = {}

        # 1. Tier: idempotent, retry freely.
        outcome["set_tier"] = await self._safe(
            "set_tier", [CUSTOMER, "gold"], "set customer 77's tier to gold"
        )

        # 2. Points: keyed, so retries and replays are recognised as one request.
        award_key = f"{workflow.info().workflow_id}/award/{CUSTOMER}/{POINTS}"
        outcome["award"] = await self._safe(
            "award",
            [CUSTOMER, POINTS, award_key],
            f"award customer 77 {POINTS} loyalty points (request key {award_key})",
        )

        # 3-5. No keys: at most once each, a person told if the outcome is unknown.
        outcome["open_case"] = await self._once(
            "open_case",
            [CUSTOMER, "Customer 77 was upgraded to gold."],
            "open a case for the account team saying customer 77 was upgraded to gold",
        )
        outcome["book_call"] = await self._once(
            "book_call",
            [CUSTOMER],
            "book an introductory call with an account manager for customer 77",
        )
        outcome["email"] = await self._once(
            "email",
            [CUSTOMER, "Welcome to gold! Thank you for being with us."],
            "email customer 77 to welcome them to gold",
        )

        return outcome

    async def _safe(self, name: str, args: list, what: str) -> str:
        try:
            await workflow.execute_activity(
                name,
                args=args,
                start_to_close_timeout=timedelta(seconds=30),
                schedule_to_close_timeout=timedelta(days=1),
                retry_policy=RETRY_SAFE,
            )
            return "done"
        except ActivityError as err:
            # Repeating is harmless, so a person can simply do it again.
            await self._report(
                f"Could not {what} after a day of retries ({err}). "
                f"It is safe to do again: please do it by hand."
            )
            return "failed"

    async def _once(self, name: str, args: list, what: str) -> str:
        try:
            await workflow.execute_activity(
                name,
                args=args,
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=AT_MOST_ONCE,
            )
            return "done"
        except ActivityError as err:
            # The request may or may not have reached the service; retrying could
            # do it twice, so a person checks instead.
            await self._report(
                f"Unknown whether we managed to {what} (the attempt failed: {err}). "
                f"Please check, and do it by hand only if it was not done."
            )
            return "unknown"

    async def _report(self, message: str) -> None:
        # report is how a person is told; keep trying until it gets through.
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RETRY_SAFE,
        )
