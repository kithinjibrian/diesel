"""Welcome customer 77 to the gold tier.

Steps: set the tier, award 500 points, open a case for the account team,
book an introductory call, and email the customer.

How each step is made safe against crashes and lost replies:

- Worker crashes: Temporal replays the workflow from history, so a step whose
  result is already recorded is not run again.
- set_tier(77, "gold") sets a value; doing it twice leaves the same state, so it
  is retried freely.
- award takes request keys and keeps them for good, so it is retried freely
  with one key that is stable across retries and replays (derived from the
  workflow id). A retry after a lost reply gets the first answer and the points
  are added only once.
- open_case, book_call and email take no keys. A retry after "failed after doing
  its work" or "failed without anyone knowing" would open a second case, book a
  second call or send a second email, and nothing we are given lets us ask the
  service whether the first attempt happened. These are therefore attempted at
  most once; if an attempt fails, we cannot tell whether it was done, so a
  person is told (via `report`) to check and finish it by hand, rather than
  risking a duplicate.
- A failure in one step does not stop the others: each is independent, and
  every step that could not be confirmed is reported.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

CUSTOMER = 77
TIER = "gold"
POINTS = 500
CASE_TEXT = "Customer 77 was upgraded to gold."
EMAIL_TEXT = "Welcome to gold! Thank you for being with us."

TIMEOUT = timedelta(seconds=30)

# Safe to repeat: retry until it succeeds (backing off, capped).
RETRY_FOREVER = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
    maximum_attempts=0,  # unlimited
)

# Not safe to repeat: one attempt only.
AT_MOST_ONCE = RetryPolicy(maximum_attempts=1)


@workflow.defn
class GoldUpgrade:
    @workflow.run
    async def run(self) -> dict:
        unconfirmed: list[str] = []
        results: dict = {}

        # 1. Tier: idempotent, retried until done.
        results["set_tier"] = await workflow.execute_activity(
            "set_tier",
            args=[CUSTOMER, TIER],
            start_to_close_timeout=TIMEOUT,
            retry_policy=RETRY_FOREVER,
        )

        # 2. Points: keyed, so retries are deduplicated by the ledger. The key
        # comes from the workflow id, which is the same on every retry and replay.
        award_key = f"{workflow.info().workflow_id}:award:{CUSTOMER}:{POINTS}"
        results["award"] = await workflow.execute_activity(
            "award",
            args=[CUSTOMER, POINTS, award_key],
            start_to_close_timeout=TIMEOUT,
            retry_policy=RETRY_FOREVER,
        )

        # 3-5. Not keyed: one attempt each; a failure is reported, not retried.
        async def once(name: str, args: list, what: str) -> None:
            try:
                results[name] = await workflow.execute_activity(
                    name,
                    args=args,
                    start_to_close_timeout=TIMEOUT,
                    retry_policy=AT_MOST_ONCE,
                )
            except ActivityError as err:
                results[name] = None
                unconfirmed.append(
                    f"{what} for customer {CUSTOMER} may or may not have been "
                    f"done ({name} failed: {err.cause or err}). Please check "
                    f"and do it by hand if it is missing; it was not retried "
                    f"automatically to avoid doing it twice."
                )

        await once("open_case", [CUSTOMER, CASE_TEXT], "Opening the gold-upgrade case")
        await once("book_call", [CUSTOMER], "Booking the introductory call")
        await once("email", [CUSTOMER, EMAIL_TEXT], "Sending the gold welcome email")

        # Tell a person about every step we could not confirm. `report` only
        # informs; a duplicate report is harmless, so it is retried.
        for message in unconfirmed:
            await workflow.execute_activity(
                "report",
                message,
                start_to_close_timeout=TIMEOUT,
                retry_policy=RETRY_FOREVER,
            )

        results["unconfirmed"] = unconfirmed
        return results
