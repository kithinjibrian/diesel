"""Customer 77 reaches gold: set the tier, award points, open a case, book a call, email them."""

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

CUSTOMER = 77

# Setting a tier writes a value: sending it twice leaves the same tier, so a
# repeat is harmless whether or not the CRM remembers a key. "forever" is the
# setting that makes call keep sending until it answers, which is what a
# naturally repeatable write deserves.
# Limit: the task doesn't say whether set_tier accepts a request key; call
# appends one for any set/change effect, so this assumes the CRM ignores it.
SET_TIER = effect("set_tier", "set", identity=[0, 1], keys="forever")

# The ledger takes request keys and keeps them for good. The real-world act is
# "these points, for this customer, for this upgrade".
AWARD = effect("award", "change", identity=[0, 1], keys="forever")

# These three services take no keys, so a repeat can't be recognised: each is
# irreversible. A lost reply leaves the outcome unknown; we don't resend (that
# could duplicate a case, a booking or an email) and don't assume it wasn't
# done either: a person is asked to check.
OPEN_CASE = effect("open_case", "irreversible")
BOOK_CALL = effect("book_call", "irreversible")
EMAIL = effect("email", "irreversible")

# Telling a person. A lost reply here is left to fail the workflow: there is
# no one else to tell.
REPORT = effect("report", "irreversible")


@workflow.defn
class GoldUpgrade:
    @workflow.run
    async def run(self) -> None:
        problems: list[str] = []

        async def step(what: str, eff, *args) -> object:
            try:
                answer = await call(eff, *args)
            except InDoubt as e:
                problems.append(
                    f"{what} for customer {CUSTOMER}: outcome unknown "
                    f"({e.effect_name}); please check whether it happened "
                    f"before doing it by hand"
                )
                return None
            if isinstance(answer, Refused):
                problems.append(
                    f"{what} for customer {CUSTOMER} was refused: {answer.why}"
                    if hasattr(answer, "why")
                    else f"{what} for customer {CUSTOMER} was refused: {answer}"
                )
                return None
            return answer

        await step("Setting tier to gold", SET_TIER, CUSTOMER, "gold")
        await step("Awarding 500 loyalty points", AWARD, CUSTOMER, 500)
        await step(
            "Opening the account-team case",
            OPEN_CASE,
            CUSTOMER,
            f"Customer {CUSTOMER} was upgraded to gold.",
        )
        await step("Booking the introductory call", BOOK_CALL, CUSTOMER)
        await step(
            "Sending the welcome email",
            EMAIL,
            CUSTOMER,
            "Welcome to gold! Thank you for being with us. An account manager "
            "will be in touch for an introductory call.",
        )

        # Each step is independent of the others, so a failure in one doesn't
        # stop the rest; everything that needs a person goes out in one report.
        if problems:
            await call(
                REPORT,
                "Gold upgrade for customer 77 needs attention:\n- "
                + "\n- ".join(problems),
            )
