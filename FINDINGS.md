# FINDINGS — what thirteen rounds of agents say about diesel

A summary of `EXPERIMENTS.md`: what diesel was meant to do for agents, what the experiments found,
what changed in diesel because of them, and what is still unknown. Each claim points to the round
that supports it. The rounds themselves, with setups, tables and caveats, are in `EXPERIMENTS.md`.

## The question

diesel is a VM for durable programs: programs that run for days, wait for people, and survive
crashes without doing anything twice or losing a step. The bet was that agents write such programs
more correctly in diesel than in an ordinary language, because diesel makes the program declare
what each effect does to the world, and then enforces it. Questions that come before the bet, such
as whether durability is the right problem, are in `VISION.md` and `DURABILITY.md`.

**The short answer:** yes, agents write more correct durable programs with diesel than without it.
The help comes from diesel's rules, and a library on a durable-execution platform can carry each
rule tested so far. On real Temporal, such a library closed the one gap agents left (round 13).
The one thing only a VM can do, tracking what each effect rests on, has not yet helped an agent.

## How it was tested

- **Agents and tasks:**
  - Fresh agents (Claude, one model throughout) wrote programs from a task and a reference or
    guide, and nothing else.
  - Tasks were written the way a user would ask: refunds, approvals, shipments, payouts, emails.
    Each had a trap.
- **Grading:**
  - Programs were graded under 300 seeds of crashes, lost and unknown replies, torn and lost files,
    and two-day outages, plus each task's scenarios.
  - Every grader was first checked against a reference solution (which must pass) and a naive one
    (which must fail).
- **Arms, added as the question sharpened:**
  - diesel;
  - plain Python saving its own state (rounds 2 to 6);
  - Python on a simulated durable-execution platform in the style of Temporal (round 8);
  - that platform requiring each call's kind (round 9);
  - and that with a freshness option (rounds 10, 11);
  - real Temporal (round 12), and real Temporal with `diesel_temporal`, a library carrying the
    rules (round 13).

## What the experiments found

### 1. diesel removes the failures that sink hand-written durable code (rounds 2 to 6)

Plain Python agents failed under faults again and again, always in the same two ways:
- **Writes ordered wrongly around a crash:** "reported" saved before the person was told, or a time
  saved in a separate write from what it timed. All 15 failures traced in rounds 2 to 4 were this.
- **Effects done twice,** once no guide told them to guard against it (round 5: every unguided
  failure).

diesel programs had neither: the journal orders the writes, and declared kinds stop the repeats.

| Round | diesel | plain Python |
| --- | --- | --- |
| 2 | 9 of 9 (after decision 38) | 5 of 9 |
| 3 | 15 of 15 | 8 of 15 |
| 5 (no guide) | 6 of 9 (in one world, see below) | 3 of 9 |
| 6 | 6 of 6 | 2 of 6 |

### 2. Durable execution alone is not enough; declaring each effect's kind is what helps (round 8)

- **The platform:** a Temporal-style platform journals and replays, so ordering mistakes vanish.
  But a call runs at least once unless the program limits it.
- **The result:** on round 5's tasks, 6 of 15 passed. Every failure was an email sent twice: the
  agent passed an idempotency key to a service that ignores keys, and let the platform retry.
- **The agents saw the risk and went ahead:** "Nothing in the platform lets us rule that out." The
  platform did.
- **diesel's agents** had to declare each effect's kind, and declared every email `irreversible`.

**On real Temporal (round 12),** the same tasks scored 9 of 15.
- **The difference:** all 15 agents capped retries on the emails and other one-off messages, so
  round 8's failure almost vanished.
- **The remaining failures:** all five `batch` agents chose to let a request to the manager retry,
  judging a duplicate harmless; the grader counts it as a broken rule.
- **The correction:** our simulated platform overstated the gap for real tools on the obvious
  cases. The question is still left to the agent's judgement, and diesel's identity keys made the
  remaining one moot.

### 3. A library can carry the declaration (round 9)

The same platform, requiring a kind on every call and applying diesel's rules: 13 of 15, with one
wrong kind. Most of diesel's measured advantage carries over to a library.

**On real Temporal (round 13),** `diesel_temporal` makes every call go through a declared effect:

| | Temporal with the library | plain Temporal |
| --- | --- | --- |
| round 13 | 17 of 20 confirmed; 20 had three unfinished programs finished clean | 14 of 20 |

- **The lead is round 12's one failure, fixed every time.** All five library agents declared the
  manager request a `change` keyed by the order, with an unknown key lifetime: sent once, and in
  doubt to a person. In round 12 all five plain agents let it retry.
- **A task built to catch judgement didn't:** on `upgrade`, plain agents ran every service that
  takes no keys once, 5 of 5, against a prediction of 1 or 2.
- **So:** the library's help on real Temporal is real but narrow. It closes one gap the platform's
  idiom leaves open, and found no other.
- **Unfinished:** three `batch` programs were cut off by the harness's time limit while correctly
  waiting days for a person. Their regrade was stopped when the experiments ended, with no rule
  broken in any seed they reached.

### 4. Agents guess facts they aren't given (round 9, the correction, decision 42)

- **The facts at issue:** no task said how long a payment provider keeps idempotency keys. Agents
  on every platform guessed too long or left it unset.
- **The worlds disagreed on purpose:** diesel's simulator believed the program's own figure, so the
  guesses passed. The Python world used a day, so they failed.
- **In one world:** with the simulator fixed (decision 41), round 5's diesel score was 6 of 9, not
  9 of 9.
- **The change to diesel (decision 42):** an unstated lifetime now means *unknown*, and an unknown
  lifetime never resends. That turned round 2's programs, which stated none, into passes. It can't
  catch round 5's, which stated a wrong figure.

### 5. Freshness needs support, and a library's is enough when the facts are named (round 10)

| | diesel | Python, kinds and fresh | Python, kinds only |
| --- | --- | --- | --- |
| round 10 | 8 of 8 | 8 of 8 | 5 of 8 |

- **The kinds-only failures:** all three read the clock *after* the fact they were timing. A replay
  after an outage reaches that line two days late, and the old fact looks new. Round 9's one
  non-kinds failure was the same mistake.
- **With a freshness option** measured from recorded times, the library matched diesel.

### 6. Tracking what an effect rests on found a fact agents missed, and it cost the task (round 11)

| | diesel | Python, kinds and fresh | Python, kinds only |
| --- | --- | --- | --- |
| round 11 | 4 of 6 | 6 of 6 | 6 of 6 |

- **The setup:** the rule was stated in general ("no information more than 30 minutes old"), with
  no list of facts.
- **Every agent found all four facts.** Every diesel agent used the blanket form, `fresh 30
  minutes`, and exempted the manager's decision.
- **What went wrong:** two of them also branched on the *reply to the approval request*. The VM
  counted that reply as something the refund rested on, hours old, and refused the refund as stale.
- **That fact was one the task meant to exempt.** One agent had exempted it and passed.
- **So:** the tracking did its job and found a fact the agents missed. But the blanket form asks
  the agent to know every fact in order to exempt the right ones, which is what it was meant to
  spare them.

### 7. diesel's model fit poorly once, and a new instruction fixed it (rounds 4, 7)

- **Round 4:** every diesel agent said that asking three suppliers under one deadline couldn't be
  expressed, and bought at the worse price.
- **The change:** `GATHER` (decision 40).
- **Round 7:** with `GATHER`, 3 of 3 bought at the best price.
- **Elsewhere,** reminders and racing events were expressible with what existed.

### 8. Provenance never caught a mistake, because no agent made one (rounds 1, 2, 5, 6)

- **What was tested:** traps for untrusted text and stale facts.
- **Every agent in both arms avoided every trap,** guided or not.
- **diesel's taint rule twice blocked correct programs:**
  - round 2: checking whether an untrusted read was refused;
  - round 6: comparing untrusted text with trusted data.
- **Status:** decision 38 fixed the first. Clearing taint after a check is deferred until a task
  shows agents slipping.

## What changed in diesel because of the experiments

| Found | Changed |
| --- | --- |
| Checking whether an untrusted read was refused tainted everything after it (round 2) | A refusal counts for freshness, never for taint (decision 38) |
| Asking several suppliers under one deadline couldn't be expressed (round 4) | `GATHER`, and the simulator runs it (decision 40) |
| The simulated world answered by ask, not by time (round 4) | Scripted answers on a timeline (decision 39) |
| The simulator believed the program's own key lifetimes (round 9) | The scenario says how long a service keeps keys (decision 41) |
| An unstated key lifetime meant "for ever" and refunded twice (correction) | Unstated means unknown, and never resends; `keys forever` says otherwise (decision 42) |
| A replayed fault was reported as a broken rule (regrade) | It ends `Faulted`, as without a crash |
| The simulator's stand-in person did effects the world refuses (regrade) | The person goes through the same service |
| A program that kept asking hung the simulator (round 10) | A run is stopped after 500 effects, and that breaks a rule (decision 43) |

## What the experiments don't show

- **One model.** Claude wrote the tasks, the guides, the graders and the programs. Blind spots are
  shared.
- **Small cells:** three to six agents. The kinds of failure are the stronger signal; the totals
  are not.
- **Our own simulations:** the Temporal-style platform is ours, simpler than the real one. On real
  Temporal (round 12) agents did better than on ours, so our platform understated the durable arm.
- **Graders shaped after seeing programs, several times.** Each change is recorded where it was
  made, and was checked against reference and naive programs. Most were mistakes in the graders or
  the simulated worlds that failed correct programs:
  - round 3's `relabel` identity;
  - lookups given a timeout in rounds 5 and 10;
  - round 10's short balance;
  - round 11's renewed approval and its unsettled doubt.
  One write-up gave the wrong cause before it was tested (round 11).
- **Harnesses with time limits.** Programs that wait days correctly, polling often, made Temporal's
  test harness slow enough to hit its limit (round 13). Results that depend on a limit say so.
- **Untested:** repair of live runs, state as a value, agents using the simulator themselves, and a
  task where a fact an agent misses matters.

## What it means for diesel

- **Keep the rules, and make them impossible to skip.** Declared kinds, an unknown key lifetime
  as the safe default, and freshness are what agents measurably need. Each worked because it asked
  a question the agent would otherwise not have asked. A front end should make them required syntax,
  not options with defaults.
- **The rules are portable.** A library on a durable platform carried each of them nearly as well,
  and on real Temporal it measurably helped (round 13).
  If diesel is to be more than its rules, the evidence must come from what a library can't do:
  - tracking what an effect rests on, perhaps once a program can see it (the OPEN question
    "Showing what an effect rests on");
  - repair;
  - state as a value.
- **Coarse tracking has a cost.** Taint and freshness both follow everything that steered a
  branch, which is sound. Three times (rounds 2, 6, 11) that caught a correct program. The cost has
  so far been larger than the benefit.

## Open threads

- **OPEN in `DECISIONS.md`:**
  - showing what an effect rests on;
  - a limit on instructions between stops.
- **Deferred:** clearing taint after a check.
- **The simulator's cost per effect grows with the length of a run:** about 10 seconds a seed at
  500 effects, minutes past a thousand.
- **The front end:** a language compiling to diesel, with the rules above as required syntax.

## How it ended

The experiments, and the project, stopped after round 13.

- **What holds:** the rules in `RULES.md`. Agents measurably write more correct durable programs
  when a platform makes them declare each effect's kind, keys effects by identity, treats an
  unknown key lifetime as unsafe, and measures freshness from recorded times.
- **Where they live:** a library carries them nearly as well as diesel's VM. `diesel_temporal`
  carries rules 1 to 4 as far as raising doubt; settling doubt by a person, freshness and showing
  decisions were never built into it.
- **Why no language:** a language would mostly add enforcement, which a lint check nearly gives,
  and agents would lose what they already know of Python and Temporal. The one thing only a VM or
  language can do, tracking what an effect rests on, cost a correct program and never caught a
  mistake. Repair and state as a value were never tested.
- **What is left as it is:** diesel's VM and simulator, the library, the graders and every round's
  programs. The open threads above stay open.
