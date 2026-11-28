"""Workflows for the call tests: each calls one declared effect and says how it went."""

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

EFFECTS = {
    "read": effect("stub", "read"),
    "set_forever": effect("stub", "set", identity=[0], keys="forever"),
    "change_forever": effect("stub", "change", identity=[0], keys="forever"),
    "change_unknown": effect("stub", "change", identity=[0]),
    "change_hour": effect("stub", "change", identity=[0], keys=timedelta(hours=1)),
    "change_anonymous": effect("stub", "change", keys="forever"),
    "irreversible": effect("stub", "irreversible"),
    "irreversible_skip": effect("stub", "irreversible", doubt="skip"),
}


def outcome(result):
    if isinstance(result, Refused):
        return {"refused": result.why}
    return {"answer": result}


@workflow.defn
class CallOnce:
    """Calls the named effect once with `args`."""

    @workflow.run
    async def run(self, name: str, args: list) -> dict:
        try:
            return outcome(await call(EFFECTS[name], *args))
        except InDoubt as d:
            return {"in_doubt": d.key, "effect": d.effect_name}


@workflow.defn
class CallTwice:
    """Calls the named effect twice with the same arguments, a timer between."""

    @workflow.run
    async def run(self, name: str, args: list) -> list:
        first = await call(EFFECTS[name], *args)
        await workflow.sleep(timedelta(seconds=1))
        second = await call(EFFECTS[name], *args)
        return [first, second]


@workflow.defn
class Misuse:
    """Calls with a bare name, or too few arguments for the identity; reports the error."""

    @workflow.run
    async def run(self, how: str) -> str:
        try:
            if how == "bare":
                await call("stub", 1)
            else:
                await call(EFFECTS["change_forever"])
        except (TypeError, IndexError) as e:
            return type(e).__name__
        return "no error"
