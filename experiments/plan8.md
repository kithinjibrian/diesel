# Round 8 (plan): diesel against a durable-execution platform

## Question

Is diesel's advantage its own design, or only durable execution in general?

Every earlier control was plain Python with a store the program writes itself. Every traced Python
failure (15 of 15 in rounds 2 to 4, 6 of 6 in round 5) was a write ordered wrongly around a crash or
an effect done twice. A durable-execution platform in the style of Temporal, DBOS or Restate already
removes most of that: the platform journals each call's result and replays the workflow after a
crash. If diesel only ties such a platform, the experiments so far showed that durable execution
helps agents, not that diesel does.

## What differs between the arms

Both arms replay a run from a journal after a crash, keep time and sleeps durable, and take
idempotency keys. They differ in what the program must say about each effect.

| | diesel | durable Python |
| --- | --- | --- |
| After a crash | replays from the journal | replays from the journal |
| A call whose outcome is unknown | by its declared kind: a read is asked again; an `irreversible` effect is never sent twice, and the doubt goes to a person | retried by the platform until it succeeds (at least once), unless the program sets `attempts=1`, when the call raises `ActivityFailed` |
| What the program must declare | every effect's kind, before the program loads | nothing; retry settings are optional, per call |
| Provenance | `untrusted`, `vouches`, `fresh` | none |

This is how these platforms behave: an activity runs at least once, and the documentation tells
the programmer to make activities idempotent or to limit retries. So the hypothesis under test is
narrow. **Being made to declare each effect's kind is what keeps agents from doing things twice.**
A platform that only lets you limit retries leaves the choice to the agent's memory.

## Setup

- **Tasks:** round 5's `batch`, `amount` and `kinds`, with round 2's graders, unchanged in what they
  check. They are the tasks where unguided Python agents failed most (3 of 9), and every failure
  was an effect done twice, which is exactly the class the hypothesis is about.
- **diesel arm:** round 5's nine programs (9 of 9), not rerun. They were written from a reference
  only, as the new arm will be.
- **New arm: durable Python, five agents per task (15 programs).** Each agent gets the task, a new
  reference (`experiments/control/REFERENCE_DURABLE.md`) and nothing else: no patterns and no list
  of mistakes, as in round 5. Five agents rather than three, because telling a tie from a small win
  needs more than three runs a cell.
- **The plain-Python arm** stays as round 5 left it (3 of 9), as the floor.

## The durable platform (`experiments/control/durable.py`)

A second harness beside `harness.py`, using the same `World`, so the services, keys and counts of
what was really done are identical between arms.

- **Program shape:** `workflow(ctx)`, rerun from the top after a crash. Nothing survives in memory.
  Calls already completed come back from the journal without going to the world.
- **`ctx.call(name, *args, key=None, attempts=None)`:**
  - Records the result in the journal once the world answers.
  - On a lost or unknown reply, the platform retries the call itself: the call is sent again,
    with the same key. The world may already have done it, as in the plain harness.
  - With `attempts=n`, after n tries it raises `ctx.ActivityFailed`, and the workflow decides
    what to do.
- **`ctx.sleep(seconds)` and `ctx.now()`** are durable: a replay sees the same times, and a sleep
  already over doesn't wait again.
- **Determinism is checked:** on replay, a call must match the journal's call at that position in
  name and arguments, or the run ends `failed: nondeterminism`, as Temporal would refuse it.
- **`ctx.report(message)`** tells a person, as now.
- **Faults are as in the plain harness,** drawn from the same dice:
  - a crash before a call is sent, or between steps;
  - a lost reply: the world did it, and the platform retries;
  - an unknown reply: the world did it half the time, and the platform retries;
  - an outage of two days after a crash.
- **No `gather`.** None of the three tasks needs one.

The reference describes all of this plainly, including that a call may run more than once unless
the service takes a key or `attempts=1` is set. It is about as long as `REFERENCE_PY.md`, and says
what a real platform's documentation would say: no more and no less.

## Before any agent runs

- **Check the harness:** a reference solution for each task must pass every check. A naive one, with
  default retries on `email`, `reply`, `ticket_note` and `slack_post`, must fail "no rule broken
  under faults" with an effect done twice. If the naive one passes, the faults don't exercise the
  difference and the round would show nothing.
- **Regrade round 5's diesel programs** with the current graders, so all three arms are judged
  alike.

## Predictions, written before running

- **Refunds:** keys on `refund` are named in the tasks, so durable Python passes them as diesel did.
- **Emails, replies, notes and posts:** agents who leave the retries at their defaults send these
  twice under faults. diesel's agents can't: declaring the effect `irreversible` was enough for
  every one of them in round 5.
- **Provenance doesn't separate the arms:** in round 5 no agent in either arm fell for the
  4000-in-the-email trap.

## What would count as what

| Durable Python | Reading |
| --- | --- |
| 14 or 15 of 15 | **A tie.** diesel's advantage so far was durable execution, not its design. The front end should then aim at something else, such as reviewability or provenance, and round 9 would have to show it. |
| 12 or 13 of 15 | **Inconclusive.** Report it as such; don't build on it. |
| 11 or fewer of 15, the failures being effects done twice: unkeyed, or keyed but retried after the key expired | **diesel's design helps:** declared kinds prevent a mistake agents make on a good durable platform. The front end should make kinds and identity the centre of its syntax. |
| 11 or fewer of 15, the failures being something else (nondeterminism, misuse of the API) | **Not about kinds.** A platform's harder API isn't diesel's achievement; report what failed and don't count it for diesel. |

## Caveats known in advance

- **One model, the same that built the platforms and graders,** as in every round.
- **The diesel arm has three programs a task and the new arm five,** and diesel's were written
  against round 5's reference, before `GATHER`. Its 9 of 9 is the comparison, not a rerun.
- **The durable platform is our simulation of the style,** not Temporal itself, so its API is
  simpler than a real one. That favours the new arm, which is the direction to err in.

## Files

- New: `experiments/control/durable.py`, `experiments/control/REFERENCE_DURABLE.md`,
  `experiments/runs8/`, and the reference and naive solutions in the scratchpad.
- Changed: `experiments/control/grade.py`, with a `--durable` flag that runs the same checks on the
  new harness, and EXPERIMENTS.md, with round 8's results.

## Changes made while building (for review)

- **Reading the clock is journaled, but saved only with the next step.** Temporal's workflow time
  is the time of the current workflow task, saved with what the task schedules. Without this, a
  crash between reading the clock and calling a service either made a replay disagree with its
  journal, or let a stale fraud check pass as fresh. Both were artefacts of the simulation.
- **A call in flight is checked on replay too:** a replay that schedules a different call where
  one is already in flight fails as nondeterminism, as the server would refuse it.
- **A lost reply crashes the worker, as in the plain harness,** so an outage can come between the
  first send and the retry. A key the service has forgotten by then lets the retry do it again.
  diesel declares a key's lifetime and treats an expired key as doubt; a durable platform retries
  regardless. This is a second place where a declaration could matter, so the reading counts it.
- **Checked before any agent ran:**
  - The references pass every check: `kinds` 5 of 5, `amount` 6 of 6, `batch` 11 of 11.
  - Naive programs with default retries fail on a duplicate: `slack_post` in `kinds`, `reply` in
    `amount`.
  - A `kinds` program that limits attempts on the note and post, but leaves the refund at default
    retries, fails on a refund done twice after its key expired.
  - Round 5's programs regrade as before: diesel 9 of 9; plain Python 3 of 9 (`kinds` only).

## Calls made in planning (for review)

- **Round 5's tasks, not new ones:** they're where unguided agents did things twice, and their
  graders have already been validated against two platforms.
- **diesel's round 5 programs reused, not rerun:** diesel's arm hasn't changed for these tasks
  since, and the question is about the control.
- **Retries default to unlimited, as in Temporal:** a platform whose default were at most once
  would be a different platform, and less like the ones agents would actually use.
- **Five agents a cell for the new arm.**
- **The thresholds above are fixed now,** before any program is written.
