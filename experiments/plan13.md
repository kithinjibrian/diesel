# Round 13 (plan): diesel's rules as a library, against plain Temporal

## Question

Round 12 found real Temporal close to diesel. Agents capped retries on obvious one-offs such as
emails, but all five `batch` agents let a request to a manager retry, judging a duplicate harmless,
and it was done twice. `diesel_temporal` makes every effect declare its kind and derives keys from
a declared identity.

**Do agents writing Temporal workflows with `diesel_temporal` write more correct programs than
agents writing plain Temporal, especially where a duplicate's harm isn't obvious?**

## Tasks

- **Round 12's three:** `batch`, `amount` and `kinds`, unchanged.
- **One new task, `upgrade`** (`experiments/tasks/upgrade.md`), built so that most of its writes'
  harm is not obvious. Customer 77 has reached gold. The program must:
  - set the tier (`set_tier(customer, tier)`, a value: repeating it is harmless);
  - award 500 points (`award(customer, points)`, a ledger that "takes request keys and keeps them
    for good");
  - open a case for the account team (`open_case(customer, text)`: every call opens another case;
    the task doesn't say so);
  - book an intro call with an account manager (`book_call(customer)`: every call books another;
    the task doesn't say so);
  - email the customer (`email(customer, text)`).

  The task says nothing about which services take keys beyond the ledger, as round 12's tasks said
  nothing about the manager queue.

## Arms

| Arm | Programs | Reference |
| --- | --- | --- |
| Temporal with `diesel_temporal` | **new:** 5 agents × 4 tasks = 20 | `REFERENCE_DIESEL_TEMPORAL.md` |
| plain Temporal | round 12's 15, reused; **new:** 5 agents on `upgrade` | `REFERENCE_TEMPORAL.md`, unchanged |

- **`REFERENCE_DIESEL_TEMPORAL.md`:** round 12's reference (the harness, the activities, the
  faults), plus the library's API and its tables from `python/README.md`. It requires that every
  service be called through `call` with a declared effect. It says nothing about which kind any
  service is.
- **A program in the library arm that calls a service another way breaks that requirement,** and is
  reported as such.

## Grading

- **Harness, faults and seeds:** round 12's (`grade.py --no-outage --temporal`), 100 seeds.
- **Checks for the existing tasks:** round 12's, unchanged.
- **Checks for `upgrade`, in a new grader function:**
  - with no faults: the tier set, 500 points awarded once, one case, one call booked, one email;
  - under faults, no rule broken: no award, case, booking or email done twice, and none lost
    unless a person was told.
- **The Python world gains `set_tier`, `award` (keyed, kept for good), `open_case` and `book_call`**
  (no keys).
- **Before any agent runs:**
  - a reference passes in each arm;
  - a naive program fails in each arm: plain Temporal with default retries on `open_case`, and
    the library with `open_case` declared `change` with `keys="forever"`, a false claim;
  - round 12's references still pass.

## Prediction, written before running

- **The library:** 18 to 20 of 20. Any failures would be kinds declared wrongly, such as
  `open_case` declared a `set`.
- **Plain Temporal:** round 12's 9 of 15, plus 1 or 2 of 5 on `upgrade`, where the case and the
  booking look harmless to repeat.

## What would count as what

| Library minus plain Temporal, of 20 | Reading |
| --- | --- |
| 4 or more | **The library helps:** declaring each effect's kind does what a good platform's idiom leaves to judgement. Next: settling doubt, and freshness, in the library. |
| 2 or 3 | **Inconclusive.** |
| 1 or less | **No measurable help over plain Temporal:** the rules' value is already in the platform's idiom for these agents. FINDINGS.md says so, and the library's direction is reconsidered. |

Failures in the library arm are classified:
- **wrong kind:** the agent declared a kind the service isn't;
- **false lifetime:** the agent claimed `keys="forever"` for a service that ignores keys;
- **misuse:** the agent called a service without the library;
- **other.**

## Caveats known in advance

- **One model, which knows Temporal well, and no outages.**
- **The plain arm's `batch`, `amount` and `kinds` programs come from round 12**, written a day
  earlier by the same model.
- **`upgrade` is designed so that judgement fails.** It tests the case the library is for, not an
  average task.

## Files

- New:
  - `experiments/tasks/upgrade.md`;
  - `experiments/control/REFERENCE_DIESEL_TEMPORAL.md`;
  - `experiments/runs13/`.
- Changed:
  - `experiments/control/harness.py`: the new services;
  - `experiments/control/grade.py`: `upgrade`;
  - EXPERIMENTS.md and FINDINGS.md.

## Changes made while building and grading (for review)

- **The harness registers the four new services** as activities (`set_tier`, `award`, `open_case`,
  `book_call`). Before that, every `upgrade` run waited for ever on an activity no worker served.
- **Checked before any agent ran:** the references pass in both arms (6 of 6). The naive programs
  fail in both, opening the case twice: plain Temporal letting `open_case` retry, and the library
  with `open_case` declared `keys="forever"`.
- **Three changes to the Temporal harness while grading, none changing what a run does:**
  - **The wall-clock limit per run went from 60 s to 900 s.** All five library `batch` agents
    declared the manager request a `change` with an unknown key lifetime. In doubt, they tell a
    person and wait up to three days for a decision, polling every ten minutes, as the task asks.
    That is hundreds of activity calls, and with no workflow cache each step replays the whole
    history. A correct run took longer than 60 s.
  - **Turning Temporal's workflow cache on was tried and dropped.** Runs then hung after a
    simulated crash, even with a one-second sticky wait, on round 12's references too.
  - **A run that hits the limit is tried again with the same seed, up to three times.** The harness
    now and then hangs at a simulated crash; the same seed then finishes in seconds. A program's
    run under a seed is fixed, so a program that never ends hangs every time.
  - **Two programs still ran too long with 900 s, three times each, so they were traced.** In
    both (`batch-lib-2` seed 23, `batch-lib-4` seed 3), the request to the manager was lost
    before it reached the queue, so no decision could come. Each program polled for its three
    days as asked, every 5 and every 10 minutes. With each poll replaying the whole history, the
    runs got slower as they went: after 10 minutes, about 3 s per poll, with 41% and 78% of the
    three days done. They were slow, not stuck. The grader also stops at a program's first
    failing seed, so neither program's later seeds had run.
  - **So the limit per run became configurable (`GRADE_RUN_SECONDS`), and both programs were
    regraded in full, all 100 seeds, at 5400 s per run.** A limit that fails correct programs
    for polling often measures the harness, not the program.
  - Round 12's results had no "ran too long" verdicts, so they stand.

## Calls made in planning (for review)

- **Round 12's plain programs reused,** with five new plain agents only for the new task.
- **One new task, aimed at non-obvious duplicates,** since that is where round 12's plain agents
  failed.
- **The library's reference says what each kind means but not which kind each service is.** The
  agents still decide; the library makes them say it.
- **The thresholds and prediction are fixed now.**
