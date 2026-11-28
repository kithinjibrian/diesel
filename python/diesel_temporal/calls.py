"""Calling a declared effect from a workflow: its key, its retries, and what its outcome means."""

from dataclasses import dataclass
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

from .effects import WRITES, Effect

NOT_DONE = "NotDone"
IN_DOUBT = "InDoubt"


class NotDone(ApplicationError):
    """Raised by an activity when the service definitely didn't do it, such as a card declined:
    never retried, and the workflow's `call` returns `Refused(why)`."""

    def __init__(self, why):
        super().__init__(str(why), type=NOT_DONE, non_retryable=True)


class InDoubt(ApplicationError):
    """Raised by `call` when an effect's outcome is unknown and it can't safely be sent again: a
    person must check it, by its key. Left uncaught, it fails the workflow, so it is never
    silent."""

    def __init__(self, effect, key, cause=None):
        super().__init__(
            f"{effect.name} is in doubt (key {key}): {cause}", type=IN_DOUBT, non_retryable=True
        )
        self.effect_name = effect.name
        self.key = key


@dataclass(frozen=True)
class Refused:
    """What `call` returns when an effect wasn't done: the service said no, or an irreversible
    effect declared `doubt="skip"` was in doubt (`why == "in doubt"`)."""

    why: str


def key_for(effect, args):
    """The key `effect` is sent with for `args`: from its identity when it has one, the same in
    every run; otherwise new for each use, and the same in a replay. `None` for a read or an
    irreversible effect, which are sent without one."""
    if effect.kind not in WRITES:
        return None
    if effect.identity:
        return effect.name + "/" + "/".join(str(args[p]) for p in effect.identity)
    return f"{effect.name}#{workflow.uuid4()}"


def retries(effect):
    """The retry policy and overall deadline for `effect`, by its kind's rule: reads and keys kept
    for ever until answered; a known key lifetime until it passes; an unknown lifetime or an
    irreversible effect once."""
    once = effect.kind == "irreversible" or effect.kind in WRITES and effect.keys is None
    policy = RetryPolicy(maximum_attempts=1 if once else 0, non_retryable_error_types=[NOT_DONE])
    deadline = effect.keys if isinstance(effect.keys, timedelta) else None
    return policy, deadline


async def call(effect, *args, timeout=timedelta(seconds=30)):
    """Runs `effect`'s activity from a workflow with `args`, and its key last when it has one.

    Returns the activity's answer, or `Refused` when the service definitely didn't do it.
    Raises `InDoubt` when the outcome is unknown and the effect can't be sent again, unless it is
    irreversible and declared `doubt="skip"`, when it returns `Refused("in doubt")`. Raises
    `TypeError` for anything but a declared `Effect`, and `IndexError` when the effect's identity
    names an argument not given. `timeout` bounds each attempt.
    """
    if not isinstance(effect, Effect):
        raise TypeError(f"call needs an effect declared with effect(), not {effect!r}")
    for p in effect.identity:
        if p >= len(args):
            raise IndexError(
                f"effect {effect.name}: its identity names argument {p}, "
                f"but it was given {len(args)}"
            )
    key = key_for(effect, args)
    policy, deadline = retries(effect)
    sent = list(args) + ([key] if key is not None else [])
    try:
        return await workflow.execute_activity(
            effect.name,
            args=sent,
            start_to_close_timeout=timeout,
            schedule_to_close_timeout=deadline,
            retry_policy=policy,
        )
    except ActivityError as e:
        cause = e.cause
        if isinstance(cause, ApplicationError) and cause.type == NOT_DONE:
            return Refused(cause.message)
        if effect.kind == "irreversible" and effect.doubt == "skip":
            return Refused("in doubt")
        raise InDoubt(effect, key, cause) from e
