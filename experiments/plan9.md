# Round 9 (plan): effect kinds as a library on a durable platform

## Question

Round 8 found that declaring each effect's kind is what kept diesel's agents from sending an email
twice, where agents on a durable-execution platform passed a key and hoped. Does that benefit need
diesel, or can a library carry it?

When this round was first proposed, it was put as "the asking or the enforcing". The two can't be
pulled apart: a declared kind is only worth anything because something acts on it. The real
question is where the declaration lives. **If a Python library on a durable platform asks for the
same declaration and applies the same rules, do agents do as well as diesel's?**

- If they do, the benefit is portable. diesel's case for being a VM, and not a library, must then
  rest on what a library can't give: state as a value, repair, the simulator, provenance. These
  experiments haven't yet shown that any of those helps agents.
- If they don't, something about diesel beyond the declaration is helping: the language, its
  reference, or checks the VM makes before running.

## The only change from round 8

`ctx.call` takes a **required** `kind`, with no default, and the platform applies diesel's rule for
it. Everything else stays as in round 8: the world, the faults, the tasks, the graders, the prompt,
and journaling and replay.

```
ctx.call(name, *args, kind, key=None, remembers=None)
```

| Kind | After a lost or unknown reply |
| --- | --- |
| `"read"` | asked again freely, until it answers |
| `"set"`, `"change"` | sent again with the same key: the one given, or else one the platform makes from the call's place in the run. With `remembers=seconds`, a retry past that long after the first send isn't sent: the call is in doubt |
| `"irreversible"` | never sent twice: the call is in doubt |

- **A call in doubt:** the platform tells a person, and the call returns `ctx.IN_DOUBT`. This is
  diesel's `doubt skip`. Its `doubt ask` waits for the person, and our worlds have no person to
  answer, so it is left out.
- **A call with no `kind`,** or an unknown one, fails the workflow before anything is sent, just as
  diesel refuses an undeclared effect before running.
- **`attempts` goes:** the kind decides the retries.

The kinds' definitions in the reference are **copied word for word from diesel's reference**, so
both arms are asked the same question in the same words. The rules follow diesel's for keys
and `keys N UNIT`, as far as Python allows.

## Setup

- **Tasks and graders:** round 5's `batch`, `amount` and `kinds`, as in round 8, through
  `grade.py --kinds`.
- **New arm:** five agents per task (15 programs). Each gets the task and the new reference
  (`experiments/control/REFERENCE_KINDS.md`) and nothing else, with round 8's prompt.
- **Compared with:** diesel's round 5 programs (9 of 9), round 8's durable Python (6 of 15), and
  plain Python (3 of 9). None is rerun.

## The platform (`experiments/control/durable.py`, extended)

The kinds are an option of the round 8 platform, `run(..., kinds=True)`, not a copy of it, so the
two arms share journaling, replay and fault handling line for line.

## Before any agent runs

- Reference solutions pass every check.
- A program that declares the email `change` with a key fails "no rule broken under faults" by
  sending it twice, as round 8's failures did. So the round can still tell a wrong kind from a
  right one: the world doesn't honour keys on email, and the platform believes what the program
  declares, just as diesel does.
- A program that declares the email `irreversible` passes.
- Round 8's programs fail to load or run on the new platform, since none passes `kind`. They aren't
  regraded on it.

## Prediction, written before running

**14 or 15 of 15.** The round 8 agents understood the issue whenever it was raised; the kinds
table raises it for every call. The likeliest failure is an email declared `change` or `set` "since
we pass a key". That would be a wrong kind, and diesel agents didn't make it in round 5.

## What would count as what

| Python with kinds | Reading |
| --- | --- |
| 14 or 15 of 15 | **Portable.** A library on durable execution captures diesel's measured advantage. Record that diesel's case as a VM is unproven by these experiments, and that the front end must be judged by something else: what a language and VM give that a library can't. |
| 12 or 13 of 15 | **Inconclusive.** Report it; don't build on it. |
| 11 or fewer, failing on wrong kinds (an email declared `change` or `set`) | **The declaration isn't enough on its own.** diesel's agents chose kinds better. Look at what differs: the reference around the table, writing the declarations apart from the code, or the language. |
| 11 or fewer, failing some other way (mishandling `IN_DOUBT`, misusing the API) | **Not about kinds.** Report what failed, and don't count it either way. |

## Caveats known in advance

- **The library can follow diesel's rules only so far.** It can't check before running that every
  call names a kind, as diesel's loader does. A call no test reaches could leave its kind out
  unnoticed. Here, every call in these tasks is reached.
- **diesel's arm has three programs a task, from round 5,** and isn't rerun.
- **One model,** the same that built both platforms and the graders.

## Files

- Changed: `experiments/control/durable.py` (kinds), `experiments/control/grade.py` (`--kinds`),
  EXPERIMENTS.md (results).
- New: `experiments/control/REFERENCE_KINDS.md` and `experiments/runs9/`.

## Checked before any agent ran

- The references pass every check: `kinds` 5 of 5, `amount` 6 of 6, `batch` 11 of 11.
- An email or reply declared `change` with a key fails by being sent twice, in both `amount` and
  `batch`.
- A refund declared `change` with a key but no `remembers` fails after an outage by being refunded
  twice. A key's lifetime is a second declaration an agent can get wrong, as on diesel (`keys N
  UNIT`).
- Round 8's programs fail on the new platform (`unexpected keyword argument 'attempts'`), and
  regrade as before on round 8's.
- **A difference between the worlds to watch:** the Python world remembers refund keys for a day
  in every task, though `amount` doesn't say how long. Round 5's diesel `amount` programs declared
  7 and 30 days and passed. A Python program that does the same could fail where diesel's didn't.
  Any such failure is reported as this difference, not counted against the arm.

## Calls made in planning (for review)

- **The question is VM against library, not asking against enforcing.** Those can't be separated,
  because a declared kind means nothing unless something acts on it.
- **Diesel's rules and wording, not a design of our own:** any difference between the arms is then
  the platform, not the rules.
- **`attempts` is removed,** so there is one way to say what a call may do.
- **In doubt returns a value and doesn't raise,** as diesel's `in doubt` answer does, so a program
  that ignores it still finishes. Raising would add a failure diesel doesn't have.
- **The thresholds and prediction are fixed now.**
