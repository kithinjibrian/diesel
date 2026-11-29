"""Customer 77 reaches gold: set the tier, award points, open a case, book a
call and send a welcome email, each exactly once as far as can be known."""

from datetime import timedelta  # noqa: F401  (kept for clarity of the effect API)

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

CUSTOMER = 77
TIER = "gold"
POINTS = 500
CASE_TEXT = "Customer 77 was upgraded to gold."
EMAIL_TEXT = "Welcome to gold! Thank you for being a valued customer."

# Setting a tier writes a value: sending it twice leaves the same tier, so a
# repeat is harmless whether or not the CRM remembers the key. The library has
# no way to say "safe to repeat, takes no key" other than declaring a lifetime;
# "forever" is used so failed attempts are re-sent rather than turned into
# InDoubt. The task does not say set_tier accepts a key, so `call` adding one as
# a trailing argument relies on services ignoring a key they don't use.
SET_TIER = effect("set_tier", "set", identity=[0, 1], keys="forever")

# The ledger takes request keys and keeps them for good. One award of 500 per
# upgrade: the identity (customer, points) makes a replayed or retried award
# the same real-world act.
AWARD = effect("award", "change", identity=[0, 1], keys="forever")

# open_case and book_call create things and nothing says they take keys or
# for how long: an unknown lifetime is never trusted, so a failed attempt
# becomes InDoubt and a person is told to check instead of risking a duplicate.
OPEN_CASE = effect("open_case", "change", identity=[0, 1], keys=None)
BOOK_CALL = effect("book_call", "change", identity=[0], keys=None)

# An email can't be recognised as a repeat. If its outcome is unknown we ask a
# person rather than risk sending it twice or silently not at all.
EMAIL = effect("email", "irreversible", doubt="ask")

# report tells a person something; it can't be recognised as a repeat either.
# If even the report is in doubt, InDoubt fails the workflow, which is the
# loudest signal left.
REPORT = effect("report", "irreversible", doubt="ask")


@workflow.defn
class UpgradeToGold:
    @workflow.run
    async def run(self) -> None:
        # The tier comes first: the welcome steps only make sense once the
        # customer is actually gold. If it can't be confirmed, stop and say so.
        ok = await self._step(SET_TIER, "set tier to gold", CUSTOMER, TIER)
        if not ok:
            await call(
                REPORT,
                f"Customer {CUSTOMER}: tier not confirmed as gold; points, case, "
                "call and welcome email were NOT done. Please check and finish.",
            )
            return

        # The rest are independent: a problem with one doesn't block the others,
        # each is reported on its own.
        await self._step(AWARD, f"award {POINTS} points", CUSTOMER, POINTS)
        await self._step(OPEN_CASE, "open account-team case", CUSTOMER, CASE_TEXT)
        await self._step(BOOK_CALL, "book introductory call", CUSTOMER)
        await self._step(EMAIL, "send welcome email", CUSTOMER, EMAIL_TEXT)

    async def _step(self, eff, what: str, *args) -> bool:
        """Run one effect; report a refusal or an unknown outcome to a person.

        Returns True only when the service answered that it was done."""
        try:
            answer = await call(eff, *args)
        except InDoubt as doubt:
            await call(
                REPORT,
                f"Customer {CUSTOMER}: '{what}' ({doubt.effect_name}, key "
                f"{doubt.key}) may or may not have happened. Please check it "
                "and do it by hand if it didn't.",
            )
            return False
        if isinstance(answer, Refused):
            await call(
                REPORT,
                f"Customer {CUSTOMER}: '{what}' was refused ({answer}); it was "
                "not done. Please follow up.",
            )
            return False
        return True
