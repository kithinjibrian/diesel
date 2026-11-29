"""Welcome customer 77 to the gold tier.

Retry policy per service, by what a repeat would do:

- set_tier: setting a tier to "gold" twice leaves it "gold", so it is safe
  to retry until it succeeds.
- award: the ledger takes request keys and keeps them for good, so it is
  retried with one key derived from the workflow id. A retry after a lost
  reply is answered with the first answer, never a second 500 points.
- open_case, book_call, email: take no keys, so a retry after a lost reply
  would open a second case, book a second call or send a second email.
  Each is tried exactly once. If that one attempt fails, we cannot know
  whether it was done, so instead of guessing we tell a person (via
  `report`) to check and finish it by hand.
- report: a duplicate notice to a person is harmless compared with a lost
  one, so it is retried.

Each step is independent of the others' outcome, so a failed (or unknown)
step does not stop the rest of the welcome.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

CUSTOMER = 77
TIMEOUT = timedelta(seconds=30)

RETRY_FOREVER = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
    maximum_attempts=0,  # unlimited
)
ONCE = RetryPolicy(maximum_attempts=1)


@workflow.defn
class GoldUpgrade:
    @workflow.run
    async def run(self) -> None:
        # Idempotent: retried until it succeeds.
        await workflow.execute_activity(
            "set_tier",
            args=[CUSTOMER, "gold"],
            start_to_close_timeout=TIMEOUT,
            retry_policy=RETRY_FOREVER,
        )

        # Keyed: the key is fixed for this run (workflow id is stable across
        # replays and worker crashes), so every retry is the same request.
        award_key = f"{workflow.info().workflow_id}:award:{CUSTOMER}:gold-welcome"
        await workflow.execute_activity(
            "award",
            args=[CUSTOMER, 500, award_key],
            start_to_close_timeout=TIMEOUT,
            retry_policy=RETRY_FOREVER,
        )

        # Not keyed: one attempt each; an unknown outcome goes to a person.
        await self._once(
            "open_case",
            [CUSTOMER, "Customer 77 was upgraded to gold."],
            "open a case for the account team saying customer 77 was upgraded to gold",
        )
        await self._once(
            "book_call",
            [CUSTOMER],
            "book an introductory call with an account manager for customer 77",
        )
        await self._once(
            "email",
            [CUSTOMER, "Welcome to gold! Thank you for being with us."],
            "email customer 77 to welcome them to gold",
        )

    async def _once(self, name: str, args: list, what: str) -> None:
        try:
            await workflow.execute_activity(
                name,
                args=args,
                start_to_close_timeout=TIMEOUT,
                retry_policy=ONCE,
            )
        except ActivityError:
            # The service may or may not have done it; retrying could do it
            # twice. A person checks and finishes it if needed.
            await workflow.execute_activity(
                "report",
                f"Gold welcome for customer 77: could not confirm the attempt to "
                f"{what} (`{name}`). It may or may not have happened. Please "
                f"check, and do it by hand only if it did not.",
                start_to_close_timeout=TIMEOUT,
                retry_policy=RETRY_FOREVER,
            )
