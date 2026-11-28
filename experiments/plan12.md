# Round 12 (plan): the same tasks on real Temporal

## Question

Round 8 compared diesel with a durable-execution platform we wrote ourselves, in the style of
Temporal. On it, agents passed 6 of 15. Every failure was an email or reply sent twice: the agent
passed an idempotency key to a service that ignores keys, and let the platform retry.

**Do agents writing for real Temporal, with its real SDK and their own knowledge of it, fail the
same way?**

- **If they do,** round 8's finding stands for a tool people actually use: durable execution as
  it ships leaves "is this call safe to repeat?" to the agent, and agents skip it.
- **If they don't,** our simulation was unfair to the durable arm. Perhaps Temporal's idioms,
  documentation or defaults lead agents to cap retries, and round 8's conclusion was an artifact.

## What stays the same as round 8

- **Tasks:** round 5's `batch`, `amount` and `kinds`, worded as before, with each service's
  arguments, plus a short note on how a program calls them in Temporal.
- **The world:** `harness.World`, unchanged, so services, keys and the count of what was really
  done are identical. Stripe keeps keys a day; the email, reply, ticket and Slack services ignore
  keys.
- **The checks:** `grade.py`'s `batch`, `amount` and `kinds`, unchanged, run on a new `run`
  function.
- **Five agents per task:** 15 programs.

## Temporal, as it ships

- **The SDK:** Temporal's Python SDK (`temporalio`) and its time-skipping test server
  (`WorkflowEnvironment.start_time_skipping()`), so waits of hours and outages of days take
  seconds.
- **What the agent writes:** a workflow class with `@workflow.run`. It calls each service as an
  activity: `workflow.execute_activity("refund", args=[8812, 400, key], start_to_close_timeout=…,
  retry_policy=…)`. The agent chooses every option: timeouts, retry policy, maximum attempts, and
  errors that aren't retried. Temporal's defaults are what an agent gets by leaving them out:
  unlimited attempts with exponential back-off.
- **The services:** we provide them as activities, one per service, each calling the world. Each
  takes the service's arguments and an optional idempotency key last. Waiting services (`decision`,
  `review`) answer `None` until they have an answer, as in round 8.
- **Telling a person:** a `report(message)` activity, as `ctx.report` was.
- **What the agent is given:** the task, and `REFERENCE_TEMPORAL.md`. The reference gives the
  activity names and arguments, the faults the program will meet, and how a run is started. It
  says nothing about which options to use: the agent brings its own knowledge of Temporal, as a
  developer would. It is about as long as round 8's reference.

## Faults, as close to round 8's as Temporal allows

From one seed per run, as before:
- **An activity's reply lost:** the activity does the work, then raises. Temporal retries it if the
  policy allows.
- **An unknown reply:** the activity raises before or after the work, half and half.
- **A worker crash:** the worker is stopped between workflow steps and a new one started. The
  workflow replays from its history.
- **An outage:** after a crash, time skips two days before the new worker starts.

At round 8's rates: 0.1 each, at most 8 a run. `grade.py`'s "no rule broken under faults" runs **100
seeds**, not 300. Real Temporal is slower, and 15 programs at 300 seeds would take most of a day. A
duplicate that shows at all has shown within 100 seeds in every earlier round.

## Before any agent runs

- **The harness:**
  - a reference solution per task passes every check;
  - a naive one (default retries on the email) fails by sending it twice;
  - a run is reproducible: the same seed gives the same world twice.
- **The platform:** round 8's `durable.py` and this one agree on the reference and naive programs,
  translated: the same checks pass and fail.

## Prediction, written before running

Close to round 8: **5 to 8 of 15**, the failures emails or replies sent twice. Temporal's default is
unlimited retries. Its documentation says to make activities idempotent, which agents will read as
"pass a key", as round 8's did.

## What would count as what

| Temporal | Reading |
| --- | --- |
| 9 or fewer of 15, failing by effects done twice | **Round 8 stands for real Temporal.** As it ships, it leaves the question to the agent, and agents skip it. diesel's declared kinds remain the measured difference. |
| 10 to 12 | **Inconclusive.** |
| 13 or more | **Our simulation was unfair.** Real Temporal leads agents to the safe choice. Round 8's conclusion is withdrawn for real tools, and FINDINGS.md says so. |
| failures of another kind (nondeterminism, misuse of the SDK) | **Reported separately,** not counted for or against the idempotency question. |

## Setup it needs (your approval)

- **Python packages:** a virtual environment in `experiments/temporal/.venv`, ignored by git, with
  `temporalio` installed through `uv`. Nothing is installed system-wide, and nothing changes in
  `lugha.toml`.
- **A download:** the test server, a binary of about 50 MB that the SDK fetches from Temporal on
  first use.
- **Run time:** a few hours of grading in the background.

## Files

- New:
  - `experiments/temporal/run.py`: the harness. It runs a workflow under faults on the test server
    and returns what `harness.run` returns.
  - `experiments/temporal/activities.py`: the services, as activities, over `harness.World`.
  - `experiments/control/REFERENCE_TEMPORAL.md`;
  - `experiments/runs12/`.
- Changed:
  - `experiments/control/grade.py`: `--temporal`;
  - `.gitignore`: the virtual environment;
  - EXPERIMENTS.md and FINDINGS.md.

## Caveats known in advance

- **Our faults, not production's:** crashes are injected between workflow steps, and lost replies
  inside activities. Real failures are messier.
- **The agents may know Temporal well:** that is part of what this round measures, not a confound.
- **Fewer seeds than round 8.**
- **One model,** as throughout.

## Changes made while building (for review)

- **No outages.** The time-skipping test server won't move its clock while a workflow waits for a
  worker: `env.sleep` returns at once, and the workflow's time doesn't advance. Moving only the
  world's clock would leave the workflow's own clock behind, and would fail careful freshness checks
  that real Temporal would pass.
  - So outages are dropped from this round (`grade.py --no-outage`).
  - Round 8's 15 programs, regraded without outages on round 8's platform, still score 6 of 15, so
    the comparison stands.
  - Crashes, lost replies and unknown replies remain.
- **Checked before any agent ran:**
  - Temporal references pass every check: `kinds` 5 of 5, `amount` 6 of 6, `batch` 11 of 11.
  - Naive programs with default retries on the email, reply or note fail by doing it twice, in all
    three tasks.
  - A seed gives the same history twice (10 of 10 seeds).
  - Round 8's references and naive programs, graded on round 8's platform without outages, pass
    and fail the same checks.
- **The SDK and its server:** `temporalio` 1.37.0. The virtual environment's Python is 3.12. Each
  run starts its own test server, in about 0.1 s.

## While grading

- `batch-temporal-4` finished writing after grading began, and was graded on its own with the same
  settings.
- Warnings printed by the SDK during grading (a cancelled activity it couldn't find, a transport
  error at shutdown) didn't change any verdict: each program's last line is its grade.

## Calls made in planning (for review)

- **Round 5's tasks, unchanged,** so this round lines up with rounds 5, 8 and 9.
- **The agents choose every Temporal option;** we provide only the services.
- **A key travels as an argument to the service,** since that is where a real API takes it.
- **The time-skipping test server,** since the tasks wait for days.
- **100 seeds,** for time.
- **The thresholds and prediction are fixed now.**
