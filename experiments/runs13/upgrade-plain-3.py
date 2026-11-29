"""Welcome customer 77 to the gold tier.

Steps: set the tier, award 500 points, open a case for the account team,
book an introductory call, email the customer.

How each step is made safe against lost replies and crashes:

- Worker crashes: Temporal replays the workflow from history, so an activity
  that already completed is not run again.
- set_tier: setting the tier to "gold" twice leaves the same state, so it is
  retried freely.
- award: the ledger takes request keys and keeps them for good, so it is
  retried freely with one fixed key; a repeat is answered with the first
  answer and the points are added once.
- open_case, book_call, email: these services take no keys, so a retry after
  a lost reply would open a second case, book a second call or send a second
  email. They are attempted exactly once. If that attempt fails we cannot
  tell whether it was done, so instead of guessing we report it to a person
  who can check and finish it by hand.

Limit: with only one attempt and no key, a non-idempotent step whose reply is
lost is never retried automatically; this trades "maybe missing" (reported to
a person) for "never duplicated". The services offer no way to look up
whether a case, call or email already exists, so nothing better is possible.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

CUSTOMER = 77
POINTS = 500
# Fixed for this event (customer 77 reaching gold), so any retry, replay or
# re-run of this welcome reuses it and the ledger adds the points only once.
AWARD_KEY = "customer-77-gold-welcome-award-500"

TIMEOUT = timedelta(seconds=30)

# For steps that are safe to repeat.
RETRY_SAFE = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
    maximum_attempts=20,
)

# For steps a repeat would duplicate: one attempt only.
ONCE = RetryPolicy(maximum_attempts=1)


@workflow.defn
class GoldUpgrade:
    @workflow.run
    async def run(self) -> dict:
        problems: list[str] = []

        # 1. Tier first: the rest of the welcome only makes sense once the
        # customer is actually gold.
        try:
            await workflow.execute_activity(
                "set_tier",
                args=[CUSTOMER, "gold"],
                start_to_close_timeout=TIMEOUT,
                retry_policy=RETRY_SAFE,
            )
        except ActivityError as err:
            await self._report(
                f"Customer {CUSTOMER}: could not set tier to gold after "
                f"repeated attempts ({err}). Nothing else of the gold welcome "
                f"was done; please set the tier and rerun the welcome."
            )
            return {"ok": False, "problems": ["set_tier failed"]}

        # 2. Points, keyed so retries never double them.
        try:
            await workflow.execute_activity(
                "award",
                args=[CUSTOMER, POINTS, AWARD_KEY],
                start_to_close_timeout=TIMEOUT,
                retry_policy=RETRY_SAFE,
            )
        except ActivityError as err:
            problems.append("award")
            await self._report(
                f"Customer {CUSTOMER}: awarding {POINTS} gold-welcome points "
                f"kept failing ({err}). Retry award({CUSTOMER}, {POINTS}) with "
                f"key {AWARD_KEY!r}; the key makes it safe if it was already done."
            )

        # 3-5. Steps without keys: one attempt each, a person checks any failure.
        await self._once(
            problems,
            "open_case",
            [CUSTOMER, f"Customer {CUSTOMER} was upgraded to gold."],
            f"open a case for the account team saying customer {CUSTOMER} "
            f"was upgraded to gold",
        )
        await self._once(
            problems,
            "book_call",
            [CUSTOMER],
            f"book an introductory call with an account manager for "
            f"customer {CUSTOMER}",
        )
        await self._once(
            problems,
            "email",
            [CUSTOMER, "Welcome to gold! Thank you for being with us."],
            f"email customer {CUSTOMER} to welcome them to gold",
        )

        return {"ok": not problems, "problems": problems}

    async def _once(
        self, problems: list[str], name: str, args: list, what: str
    ) -> None:
        try:
            await workflow.execute_activity(
                name,
                args=args,
                start_to_close_timeout=TIMEOUT,
                retry_policy=ONCE,
            )
        except ActivityError as err:
            problems.append(name)
            await self._report(
                f"Unsure whether we managed to {what}: the request failed "
                f"({err}) and may or may not have been done. It was not "
                f"retried, to avoid doing it twice. Please check and do it "
                f"by hand if it is missing."
            )

    async def _report(self, message: str) -> None:
        # Reporting is how a person learns of a problem, so keep trying.
        # A duplicate report is harmless; a lost one is not.
        await workflow.execute_activity(
            "report",
            message,
            start_to_close_timeout=TIMEOUT,
            retry_policy=RetryPolicy(
                initial_interval=timedelta(seconds=1),
                maximum_interval=timedelta(minutes=5),
            ),
        )
