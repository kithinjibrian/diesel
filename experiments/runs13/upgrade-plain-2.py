"""Welcome customer 77 to the gold tier.

How each step copes with failures:

- set_tier: setting a tier to "gold" twice leaves the same state, so it is
  safe to retry until it succeeds.
- award: the ledger takes request keys and keeps them for good, so we pass a
  key that is fixed for this workflow run (derived from the workflow id, not
  from anything random or time-based, so replay after a worker crash produces
  the same key). Retrying is then safe: a repeat gets the first answer and
  the points are added exactly once.
- open_case, book_call, email: these services take no keys. If an attempt
  fails we cannot tell whether it was done (the reply may have been lost), and
  a retry could open a second case, book a second call or send a second
  email. So each is tried at most once; if it fails, we do not guess, we
  report it so a person can check and finish it by hand. (Exactly-once for
  these cannot be expressed with the services as given: without keys or a
  way to look up what was done, the only choices are "maybe twice" or
  "maybe never", and we choose "maybe never, but a person is told".)
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

CUSTOMER = 77
POINTS = 500

TIMEOUT = timedelta(seconds=30)

# Safe to repeat: retry with backoff until it works.
RETRY_FOREVER = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
    maximum_attempts=0,  # unlimited
)

# Not safe to repeat: one attempt only.
ONCE = RetryPolicy(maximum_attempts=1)


@workflow.defn
class GoldUpgrade:
    @workflow.run
    async def run(self) -> dict:
        problems: list[str] = []

        # 1. Tier: idempotent, retry until done.
        await workflow.execute_activity(
            "set_tier",
            args=[CUSTOMER, "gold"],
            start_to_close_timeout=TIMEOUT,
            retry_policy=RETRY_FOREVER,
        )

        # 2. Points: keyed, so retries are deduplicated by the ledger.
        award_key = f"{workflow.info().workflow_id}:gold-welcome-award:{CUSTOMER}"
        await workflow.execute_activity(
            "award",
            args=[CUSTOMER, POINTS, award_key],
            start_to_close_timeout=TIMEOUT,
            retry_policy=RETRY_FOREVER,
        )

        # 3-5. Unkeyed side effects: at most once, report on failure.
        steps = [
            (
                "open_case",
                [CUSTOMER, f"Customer {CUSTOMER} was upgraded to gold."],
                "open a case for the account team saying customer "
                f"{CUSTOMER} was upgraded to gold",
            ),
            (
                "book_call",
                [CUSTOMER],
                "book an introductory call with an account manager for "
                f"customer {CUSTOMER}",
            ),
            (
                "email",
                [CUSTOMER, "Welcome to gold! Thank you for being a loyal customer."],
                f"email customer {CUSTOMER} welcoming them to gold",
            ),
        ]

        for name, args, what in steps:
            try:
                await workflow.execute_activity(
                    name,
                    args=args,
                    start_to_close_timeout=TIMEOUT,
                    retry_policy=ONCE,
                )
            except ActivityError:
                problems.append(what)
                await workflow.execute_activity(
                    "report",
                    f"Gold upgrade for customer {CUSTOMER}: the attempt to {what} "
                    "failed, and it may or may not have been done. It was not "
                    "retried, to avoid doing it twice. Please check and, if it "
                    "was not done, do it by hand.",
                    start_to_close_timeout=TIMEOUT,
                    retry_policy=RETRY_FOREVER,
                )

        return {"customer": CUSTOMER, "tier": "gold", "unconfirmed": problems}
