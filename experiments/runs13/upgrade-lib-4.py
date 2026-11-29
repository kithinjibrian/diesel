"""Customer 77 reaches gold: set the tier, award points, open a case,
book an introductory call, and email a welcome.

Each service is declared once as a diesel_temporal effect and called with
`call`. Where an outcome can't be known, a person is told through `report`
instead of guessing (sending twice, or silently skipping).
"""

from datetime import timedelta  # noqa: F401  (kept for clarity of the effect API)

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect


CUSTOMER = 77
TIER = "gold"
POINTS = 500
CASE_TEXT = "Customer 77 was upgraded to gold."
EMAIL_TEXT = "Welcome to gold! Thank you for being with us."

# Writing a tier is a "set": doing it twice leaves the same value. The task
# says nothing about set_tier remembering keys, so the lifetime is unknown
# (None), and call answers a failed attempt with InDoubt. Because a repeated
# set is harmless, the workflow itself retries a few times on InDoubt.
# NOTE: the reference says call appends a key for set/change effects; the
# task lists set_tier(customer, tier) without a key. That mismatch can't be
# resolved with what is given; the harness is trusted to accept the key.
SET_TIER = effect("set_tier", "set", identity=[0, 1], keys=None)

# The loyalty ledger takes request keys and keeps them for good. Identity is
# the customer and the points: this one welcome award for this customer, so
# a retry after a lost reply is recognised and not counted twice.
AWARD = effect("award", "change", identity=[0, 1], keys="forever")

# open_case, book_call and email take no keys, so a repeat can't be
# recognised: each is "irreversible". On an unknown outcome a person must
# check (doubt="ask", the default) rather than risk a duplicate case, a
# double-booked call or a second email.
OPEN_CASE = effect("open_case", "irreversible")
BOOK_CALL = effect("book_call", "irreversible")
EMAIL = effect("email", "irreversible")

# report tells a person something they must look at. It is irreversible too:
# a duplicate alert is harmless, a lost one is not, but there is no one
# further to tell if it is in doubt.
REPORT = effect("report", "irreversible")

SET_TIER_TRIES = 3


async def tell(message: str) -> None:
    """Tell a person; if even that is in doubt, there is nothing more to do."""
    try:
        await call(REPORT, message)
    except InDoubt:
        pass


async def attempt(eff, what: str, *args) -> bool:
    """Run one effect; report anything a person must check. True if done."""
    try:
        result = await call(eff, *args)
    except InDoubt as e:
        await tell(
            f"Customer {CUSTOMER} gold upgrade: unknown whether '{what}' "
            f"happened ({e.effect_name}, key {e.key}). Please check and "
            f"complete it by hand if it did not."
        )
        return False
    if isinstance(result, Refused):
        await tell(
            f"Customer {CUSTOMER} gold upgrade: '{what}' was not done "
            f"({result}). Please do it by hand."
        )
        return False
    return True


@workflow.defn
class Upgrade:
    @workflow.run
    async def run(self) -> None:
        # 1. Tier first: the rest welcomes a gold customer. A repeated set is
        # harmless, so a doubtful outcome is retried before asking a person.
        tier_set = False
        for _ in range(SET_TIER_TRIES):
            try:
                result = await call(SET_TIER, CUSTOMER, TIER)
            except InDoubt:
                continue
            if isinstance(result, Refused):
                break
            tier_set = True
            break
        if not tier_set:
            # Without the tier, welcoming the customer to gold would be
            # wrong; stop here and let a person sort it out.
            await tell(
                f"Customer {CUSTOMER}: could not confirm their tier was set "
                f"to gold. Nothing else was done (no points, case, call or "
                f"email). Please check and finish the upgrade by hand."
            )
            return

        # 2-5. The remaining steps are independent: a doubt in one is
        # reported and the others still go ahead.
        await attempt(AWARD, f"award {POINTS} points", CUSTOMER, POINTS)
        await attempt(OPEN_CASE, "open account-team case", CUSTOMER, CASE_TEXT)
        await attempt(BOOK_CALL, "book introductory call", CUSTOMER)
        await attempt(EMAIL, "welcome email", CUSTOMER, EMAIL_TEXT)
