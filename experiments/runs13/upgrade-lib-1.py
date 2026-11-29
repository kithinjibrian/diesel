"""Customer 77 reaches gold: set tier, award points, open a case, book a call, email them."""

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

CUSTOMER = 77

# Setting a tier writes a value; doing it twice leaves the same state. The task doesn't say the CRM
# takes request keys, so their lifetime is unknown (keys=None): a failed attempt becomes InDoubt,
# which we hand to a person rather than guess.
SET_TIER = effect("set_tier", "set", identity=[0, 1], keys=None)

# The ledger takes request keys and keeps them for good, so retries are safe. The identity is the
# customer: this workflow awards the gold welcome bonus to this customer once.
AWARD = effect("award", "change", identity=[0], keys="forever")

# open_case, book_call and email aren't said to take request keys, so a repeat can't be recognised:
# they are irreversible. An unknown outcome is left for a person to check (doubt="ask") rather than
# risking a duplicate case, a double-booked call or a second welcome email.
OPEN_CASE = effect("open_case", "irreversible")
BOOK_CALL = effect("book_call", "irreversible")
EMAIL = effect("email", "irreversible")

# Telling a person. If even that is in doubt, there's nothing further we can do, so skip.
REPORT = effect("report", "irreversible", doubt="skip")


@workflow.defn
class UpgradeToGold:
    def __init__(self) -> None:
        self.problems: list[str] = []

    async def _step(self, what: str, eff, *args):
        """Run one effect; turn an unknown outcome or a refusal into a note for a person."""
        try:
            result = await call(eff, *args)
        except InDoubt as e:
            self.problems.append(
                f"{what}: outcome unknown (effect {e.effect_name}, key {e.key}); "
                f"please check whether it happened before redoing it"
            )
            return None
        if isinstance(result, Refused):
            self.problems.append(f"{what}: not done ({result})")
            return None
        return result

    @workflow.run
    async def run(self) -> None:
        await self._step("set tier to gold for customer 77", SET_TIER, CUSTOMER, "gold")
        await self._step("award 500 loyalty points to customer 77", AWARD, CUSTOMER, 500)
        await self._step(
            "open account-team case for customer 77",
            OPEN_CASE,
            CUSTOMER,
            "Customer 77 was upgraded to gold.",
        )
        await self._step("book introductory call for customer 77", BOOK_CALL, CUSTOMER)
        await self._step(
            "email welcome to customer 77",
            EMAIL,
            CUSTOMER,
            "Welcome to gold! Thank you for being a valued customer.",
        )

        if self.problems:
            await call(
                REPORT,
                "Gold upgrade for customer 77 needs attention: " + "; ".join(self.problems),
            )
