"""Customer 77 reaches gold: set the tier, award points, open a case, book a call, email."""

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

CUSTOMER = 77

# Setting a tier writes a value: sending "gold" twice leaves the same state, so a repeat is
# harmless however long ago the first one was. That is what "forever" promises here, even
# though the CRM keeps no keys of its own (it gets one as an extra argument and needs none).
SET_TIER = effect("set_tier", "set", identity=[0, 1], keys="forever")

# The ledger takes request keys and keeps them for good. The identity is this customer's
# gold award: one award of 500 points per customer per upgrade.
AWARD = effect("award", "change", identity=[0, 1], keys="forever")

# open_case, book_call and email take no keys, so the service can't recognise a repeat.
# After a failed attempt the outcome is unknown; we don't resend (a second case, a second
# booking or a second email would be real), we tell a person to check instead.
OPEN_CASE = effect("open_case", "irreversible")
BOOK_CALL = effect("book_call", "irreversible")
EMAIL = effect("email", "irreversible")

# Telling a person: one argument, the message. Not recognisable as a repeat either. If even
# a report is in doubt, the workflow fails, which is itself visible to an operator.
REPORT = effect("report", "irreversible")


@workflow.defn
class GoldUpgrade:
    @workflow.run
    async def run(self) -> None:
        # The tier comes first: the welcome only makes sense once the customer is gold.
        tier = await call(SET_TIER, CUSTOMER, "gold")
        if isinstance(tier, Refused):
            await call(
                REPORT,
                f"Customer {CUSTOMER}: setting tier to gold was refused ({tier.why}); "
                "nothing else was done (no points, case, call or email).",
            )
            return

        await self._step(AWARD, "awarding 500 loyalty points", CUSTOMER, 500)
        await self._step(
            OPEN_CASE,
            "opening the account-team case",
            CUSTOMER,
            f"Customer {CUSTOMER} was upgraded to gold.",
        )
        await self._step(BOOK_CALL, "booking the introductory call", CUSTOMER)
        await self._step(
            EMAIL,
            "emailing the welcome",
            CUSTOMER,
            "Welcome to gold! Thank you for being with us: 500 loyalty points have been "
            "added to your account, and an account manager will be in touch for an "
            "introductory call.",
        )

    async def _step(self, eff, what: str, *args) -> None:
        # Each welcome step is independent of the others: one going wrong shouldn't stop
        # the rest, but it must reach a person, who knows whether to redo it.
        try:
            answer = await call(eff, *args)
        except InDoubt as doubt:
            await call(
                REPORT,
                f"Customer {CUSTOMER} gold upgrade: {what} may or may not have happened "
                f"({doubt.effect_name}, key {doubt.key}). Please check before redoing it.",
            )
            return
        if isinstance(answer, Refused):
            await call(
                REPORT,
                f"Customer {CUSTOMER} gold upgrade: {what} was refused ({answer.why}); "
                "it was not done.",
            )
