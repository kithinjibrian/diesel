## FEATURE: `diesel_temporal`: a Temporal workflow calls effects by declared kind, keyed by identity, retried by the kind's rule

## OBJECTIVE
A Temporal workflow in Python declares each effect once, then calls it. The library keys it and
decides its retries; the workflow can't call an effect without saying what it is:

```python
from datetime import timedelta
from temporalio import workflow
from diesel_temporal import effect, call, InDoubt, Refused

REFUND = effect("refund", "change", identity=[0], keys=timedelta(hours=24))  # Stripe: a day
NOTE = effect("ticket_note", "irreversible")
CRM = effect("crm_status", "set", identity=[0], keys="forever")

@workflow.defn
class Refund:
    @workflow.run
    async def run(self) -> None:
        await call(REFUND, 8812, 400)          # sent with key "refund/8812", retried for a day
        await call(CRM, 8812, "refunded")      # key "crm_status/8812", retried for ever
        try:
            await call(NOTE, 55, "Refunded.")  # sent once; never retried
        except InDoubt as d:
            ...                                # d.effect, d.key: a person must check
```

The activity behind each effect receives the key as its last argument, as the experiments'
harness already does. Run on round 12's harness, the `kinds` reference written this way passes
every check. The note can't be sent without a declaration. Declared `irreversible`, or as a `change`
with no known key lifetime, it is sent once at most. Only a false claim (`keys="forever"`) would
retry it.

This is the library's first piece: rules 1 to 4 of `RULES.md`, as far as raising doubt.
Settling a doubt by a person, freshness (rule 5) and showing decisions (rule 7) come in later PRPs.

## CONTEXT
- Read first: `RULES.md` (rules 1 to 4), decision 44 (the direction), decisions 19, 27, 42 (kinds,
  key lifetimes, unknown lifetimes in diesel); `experiments/temporal/run.py` (how activities are
  called and fail); round 12 in `EXPERIMENTS.md`.
- New, all under `python/`:
  - `pyproject.toml`: package `diesel-temporal`, imported as `diesel_temporal`.
  - `diesel_temporal/__init__.py`: `effect`, `call`, `Effect`, `InDoubt`, `Refused`, `NotDone`.
  - `diesel_temporal/effects.py`: declarations and their checks.
  - `diesel_temporal/calls.py`: keys, retry policies, outcomes.
  - `tests/`: unit tests, and tests that run workflows on Temporal's time-skipping server.
  - `.venv/`: its environment, ignored by git.
- Depends on decisions 15–44, all resolved.

## REQUIREMENTS

### Must Do
- **`effect(name, kind, identity=(), keys=None, doubt="ask")`** declares an effect, once, at
  module level:
  - `kind` is `"read"`, `"set"`, `"change"` or `"irreversible"`; anything else is a `ValueError`
    when declared.
  - `identity` holds argument positions, each once, each a non-negative int; a `read` takes none.
  - `keys` is a `timedelta`, `"forever"`, or `None` for unknown; only a `set` or `change` takes
    one.
  - `doubt` is `"ask"` or `"skip"`; only an `irreversible` effect takes `"skip"`.
  - Every refusal names the effect and what is wrong.
- **`await call(effect, *args, timeout=timedelta(seconds=30))`** runs the effect's activity from a
  workflow, and refuses at call time:
  - anything that isn't an `Effect` (a bare name included): a `TypeError`;
  - an identity position past the arguments: an `IndexError`.
- **Keys** (rule 2), for a `set` or `change` only, appended as the activity's last argument:
  - with an identity: `name/value/value…`, the same in every run and every retry;
  - without one: `name#` and a key from `workflow.uuid4()`, the same in a replay, new for each
    use.
  - A `read` and an `irreversible` effect send no key.
- **Retries** (rules 1 and 3), as the activity's `RetryPolicy` and timeouts:

  | Kind | Retries |
  | --- | --- |
  | `read` | until it answers (Temporal's default) |
  | `set`, `change`, `keys="forever"` | until it answers |
  | `set`, `change`, `keys=L` | until it answers, but no attempt after `L` from the first (`schedule_to_close_timeout=L`) |
  | `set`, `change`, `keys=None` | one attempt |
  | `irreversible` | one attempt |

- **Outcomes:**
  - an answer is returned;
  - an activity that raises `NotDone(why)` (an `ApplicationError` of type `"NotDone"`, never
    retried) means the service definitely didn't do it: `call` returns `Refused(why)`;
  - any other failure, once retries are spent or the key's lifetime is past, means the outcome
    is unknown. `call` raises `InDoubt(effect, key, cause)`, or, for an `irreversible` effect
    declared `doubt="skip"`, returns `Refused("in doubt")`.
- **`NotDone`** is exported for activity authors to raise.

### Must NOT Do
- **No settling by a person yet:** `InDoubt` is raised and the workflow decides. Waiting on a
  signal for a person is the next PRP.
- **No freshness, no time rules, no showing decisions:** rules 5 to 7 are later PRPs.
- **No changes to diesel or to the experiments.** The library imports nothing from them.
- **No dependency beyond `temporalio`.** Tests use the standard library's `unittest`.

## DESIGN
- **Why a declared `Effect` object, not a kind argument on each call:**
  - one declaration per effect, as in diesel, so two calls to the same service can't disagree;
  - a call with a bare string is refused, which is what makes the kind impossible to skip.
- **Why `schedule_to_close_timeout` for a key's lifetime:** it is Temporal's own clock on all
  attempts together, held by the server, so it survives worker crashes and replays.
- **Why the key is an argument:** a service takes a key in its request, and the activity
  implementing it is where that request is made. Headers through an interceptor are possible
  later, without changing how a workflow calls.
- **Why `workflow.uuid4()` without an identity:** it is deterministic under replay and distinct per
  call, as diesel's place-in-the-run key is.
- **`NotDone`:** a service's definite "no" (a card declined) must not be mistaken for an unknown
  outcome, or a declined refund would go to a person as if in doubt.

## TESTS
- [x] `python/tests/test_effects.py`, declarations:
  - each kind declares;
  - each bad kind, identity, `keys` and `doubt` is refused with the effect's name;
  - the same identity position twice is refused.
- [x] `python/tests/test_calls.py`, on the time-skipping server with stub activities:
  - **Keys:** an identity key is the same in two runs; a key without identity is different for
    two calls; a read and an irreversible effect send none.
  - **Retries:**
    - a `read` failing twice then answering is answered;
    - a `change` with `keys=forever` failing twice then answering is answered once, with one key;
    - a `change` with `keys=None` failing once is `InDoubt`;
    - a `change` with `keys=1 hour` failing past the hour is `InDoubt`;
    - an `irreversible` effect failing once is `InDoubt`, or `Refused("in doubt")` with
      `doubt="skip"`.
  - **Refusals:**
    - `NotDone` from any kind is `Refused(why)`, with no retry;
    - a bare string to `call` is a `TypeError`;
    - an identity position past the arguments is an `IndexError`.
- [x] Against round 12's harness: the `kinds`, `amount` and `batch` references rewritten with
      `diesel_temporal` pass every check under `--no-outage --temporal` (100 seeds).

## ACCEPTANCE
- [x] `python -m unittest` passes in `python/`; files at or under 500 lines
- [x] Formatting checked with `uvx ruff format --check python/` (a tool run, not a dependency)
- [x] Every public function and class has a docstring; `python/README.md` shows the example above
- [x] CHANGELOG; CLAUDE.md's commands gain the library's test and format commands

## CHANGES MADE WHILE BUILDING (for review)
- **`InDoubt` is an `ApplicationError`** (type `"InDoubt"`, not retryable). An uncaught plain
  exception in a Temporal workflow fails only the workflow task, which is retried for ever. An
  `ApplicationError` fails the workflow, so doubt left unhandled is loud, as the rule asks. It
  carries `effect_name` and `key`.
- **No test that a key without identity survives a replay.** Temporal doesn't compare an
  activity's arguments on replay, so a test can't observe it. Its stability rests on
  `workflow.uuid4()`, which Temporal makes deterministic under replay. The harness, whose crashes
  replay workflows, covers it in use.
- **The experiments' Temporal environment has the library installed** (editable, from `python/`),
  so references and later rounds can use it.
- **On round 12's harness, the rewritten `batch` reference no longer duplicates the request to the
  manager:** declared a `change` with an identity, it carries a key the world honours. That is the
  failure all five round 12 `batch` agents had.

## CALLS MADE IN DISCOVERY (for review)
- **Name and place:** `python/`, package `diesel-temporal`, module `diesel_temporal`. It says what
  it is (diesel's rules, for Temporal) and keeps it apart from the Lugha code.
- **The first piece is rules 1 to 4, up to raising doubt.** Settling by a person, freshness and
  showing decisions follow, each in its own PRP.
- **Effects are declared objects, and calls refuse anything else.**
- **The key travels as the activity's last argument,** matching the harness.
- **Retries map onto `RetryPolicy` and `schedule_to_close_timeout`,** with no retry logic of our
  own, so Temporal's server keeps doing what it does well.
- **`NotDone` separates a definite refusal from an unknown outcome.**
- **`unittest`, not pytest,** so the only dependency is `temporalio`; `ruff` run through `uvx` for
  formatting.
