## FEATURE: GATHER asks one effect several times at once and waits for every answer, under one shared deadline

## OBJECTIVE
A program can ask three suppliers for a quote at once and take what came within the hour:

```
.effect quote 1 read timeout 1 hours
.function main 0 6
    LOADK r1, "acme"
    NEWARR r0
    NEWARR r2
    APPEND r2, r1          ; ["acme"]
    APPEND r0, r2
    …                      ; r0 = [["acme"], ["bolt"], ["cord"]]
    GATHER r0, quote       ; one stop, three asks in flight
    ; r0 = [900, refused: timed out, 850]
```

```
$ lughac run examples/host.la -- start quotes.dasm q1
waiting: 0 quote("acme") · 1 quote("bolt") · 2 quote("cord")
$ lughac run examples/host.la -- answer quotes.dasm q1 2 850
waiting: 0 quote("acme") · 1 quote("bolt")
$ lughac run examples/host.la -- answer quotes.dasm q1 0 900
waiting: 1 quote("bolt")
$ DIESEL_NOW=… lughac run examples/host.la -- tick quotes.dasm q1     # an hour later
… the run goes on with [900, refused: timed out, 850]
```

Today a program waits for one effect at a time, each wait with its own timeout. In round 4 every
agent split the hour into fixed shares and missed the cheaper quote.

## CONTEXT
- Read first: decisions 21–23 (the journal, the host, replay), 26–28 (replies, time, labels), 37
  (arrays); the OPEN question "Waiting for several effects at once, under one deadline".
- Changes:
  - `src/instr.la`, `src/asm_reader.la`, `src/disasm.la`, `src/load.la`: the instruction.
  - `src/stops.la`: `Stop.YieldGroup`, `Request.group`, a fault.
  - `src/vm.la`: the waiting state and `resume_all`.
  - `src/journal.la`, `src/journal_bytes.la`: `Entry.group`, and `begin`'s rule on siblings.
  - `src/host.la`: `Waiting.intents`, and answers and ticks for groups.
  - `src/replay.la`, `src/snapshot.la`, `src/runs.la`, `examples/host.la`.
  - `src/sim_host.la`: a gathering program ends `Stuck` for now.
- New modules:
  - `src/gather.la`, for the instruction's work, because `vm.la` is at 489 lines;
  - `src/host_group.la`, for collecting a group's answers, because `host.la` is at 409.
- Tests: `test/gather_test.la` (VM, journal, replay, snapshot) and `test/host_group_test.la`.
- Design principle kept: the VM never runs two things at once. A group is one stop with several
  requests. Only the host has several asks in flight, and the journal already tracks each on its own.
- Depends on decisions 15–39, all resolved. This PRP resolves the OPEN question above.

## REQUIREMENTS

### Must Do
- **`GATHER rA, effect`** (ABx, like `EFFECT`):
  - `rA` holds an array of argument arrays, each as long as the effect's parameters.
  - Each element becomes one ask, at consecutive places.
  - When every ask is answered, `rA` holds an array of the answers in the order asked. Each answer
    is a value or a refusal (`refused: timed out`, `refused: <why>`).
  - An empty array gives an empty array at once: nothing is asked and the VM doesn't stop.
- **Faults at run time:**
  - `rA` isn't an array, or an element isn't one: `NotAnArray`.
  - An element of the wrong length: `WrongArgs(name, wanted, got)`.
  - More than 64 asks: `TooBig("GATHER", "asks")`.
- **Load checks:**
  - The effect must exist.
  - It must not be `irreversible`. The fault names the effect.
- **One deadline:**
  - Every ask in a group is recorded together, at the same `sent_at`, and all are of one effect.
    So they share the effect's timeout and expire together.
  - An ask still pending at the deadline is timed out. The answers that did come are kept.
- **Answers in any order:**
  - The host records each answer as it arrives.
  - The run resumes only when no ask in the group is pending.
  - A crash between answers loses nothing: the journal holds the answers that came.
- **Journal:**
  - `Entry.group` holds the place of the group's first ask, or -1 outside a group.
  - `begin` lets a group's asks be pending together. Any other unanswered earlier entry is still
    `Unanswered`.
  - Keys, identity, doubt, freshness and taint stay per entry, unchanged.
  - The journal format moves to 10.
- **Labels:** the answer array depends on every ask's place. Each ask's arguments carry the
  branch's label joined with the label of the array they came from.
- **Replay:**
  - A `YieldGroup` is checked ask by ask against the journal.
  - The first ask that differs is the divergence, so repair works unchanged.
  - When every ask is answered, the run resumes with all the answers.
- **Saved runs:**
  - The waiting state is saved as a list of requests plus whether it is a group.
  - Restore checks that a group's places are consecutive and below `asked`.
  - The snapshot format moves to 7.
- **Host:**
  - `Waiting.intent` becomes `intents: Intent[]`: every ask still to be answered, in place order.
    It holds exactly one for `EFFECT`.
  - `answer(…, seq, …)` refuses a `seq` that isn't one of them, with `NotWaiting`.
  - `tick` expires every overdue ask in the group.
  - `examples/host.la` prints every waiting ask.
- **Simulator:** a run that gathers ends `Stuck("GATHER isn't simulated yet")`, never with a wrong
  report. Simulating groups is the next PRP.

### Must NOT Do
- **No threads of control.** No code runs while asks are pending, so the order in which answers
  arrive can't change what the program does, and replay stays deterministic. Fibers are recorded
  as deferred.
- **No "first answer wins" and no partial wake-ups.** GATHER waits for every ask or the deadline.
  A race can come later as a flag on GATHER.
- **No mixing effects in one group,** and no absolute deadlines or clock reads. A program that
  needs two kinds of ask gathers twice.
- **No irreversible effects in a group.** Sends that can be in doubt stay one at a time, so doubt
  is still reported for one send. Lookups and waits are what need to run side by side.

## DESIGN
- **`Gather(u8, u16)`:**
  - It reads `rA`, writes `rA` on resume, and moves `ip` on by one.
  - `load.registers` gives `[a]`, since the arguments sit inside the array.
- **VM state:**
  - `waiting: Option<(i64, Request[], bool)>`: the register, the requests, and whether it is a
    group answered as one array.
  - `request()` stays: the first request.
  - `requests()` is new: all of them.
  - `asked` grows by the group's size.
- **`Stop.YieldGroup(Request[])`** sits beside `Yield(Request)`. `EFFECT` still yields `Yield`, so
  existing hosts see nothing new.
- **`resume_all(answers: Value[])`:**
  - It errors with `NotWaiting` when no group is waiting.
  - It errors with `WrongAnswers(wanted, got)` when the count is wrong.
  - `resume` on a group, and `resume_all` on a single wait, are `NotWaiting`.
- **Journal `begin`:** the check for an earlier pending entry skips entries whose `group` equals
  the request's. A group is recorded in one go by the host before anything is sent, so siblings
  are never seen half recorded.
- **Host `answer` on a group:**
  - Record the reply.
  - If asks are still pending, save the journal and return `Waiting` with the rest. The saved run
    is unchanged.
  - Otherwise, collect each entry's value or refusal in place order and call `resume_all`.
  - `host_group.la` holds the collecting, and the "is the group complete" test that `answer`,
    `tick` and restore share.
- **Why one effect per group:** the shared deadline then follows from the existing per-effect
  timeout, with no new deadline field in the journal.

## TESTS
- [x] `test/gather_test.la`, the VM:
  - three asks yield one `YieldGroup` at consecutive places;
  - `resume_all` puts the array in `rA`;
  - an empty array doesn't stop;
  - each fault: not an array, an element not an array, the wrong length, over 64;
  - `resume` on a group and `resume_all` on a single wait are `NotWaiting`;
  - a wrong count is `WrongAnswers`;
  - the answer's label holds every place;
  - `load` refuses an irreversible effect and an unknown one.
- [x] `test/gather_test.la`, journal and replay:
  - siblings pending together are allowed;
  - a pending entry outside the group is still `Unanswered`;
  - the group survives a journal round trip;
  - replay of a fully answered group resumes;
  - replay of a partly answered group stops waiting on the rest;
  - a changed argument in the second ask diverges at its place.
- [x] `test/gather_test.la`, snapshot:
  - a run waiting on a group saves and restores;
  - non-consecutive places are refused on restore.
- [x] `test/host_group_test.la`:
  - answers in reverse order resume once, with the array in place order;
  - a crash between two answers restores and goes on;
  - a tick past the deadline times out the pending asks and keeps the answered ones;
  - a refused answer lands as a refusal in the array;
  - answering a `seq` outside the group is `NotWaiting`;
  - a run waiting on a single effect behaves as before.
- [x] A test that the simulator ends `Stuck` on a gathering program.
- [x] Every existing test passes, once updated for `Waiting.intents`.

## ACCEPTANCE
- [x] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [x] `examples/gather.dasm` runs through `examples/host.la` as in OBJECTIVE
- [x] Every `public` item documented; CHANGELOG, CLAUDE.md (if a command changes) and
      `docs/DASM_GUIDE.md` (GATHER) updated
- [x] DECISIONS.md:
  - a decision for groups, resolving the OPEN question;
  - DEFERRED: threads of control (fibers);
  - DEFERRED: waiting for the first of several.

## CHANGES MADE WHILE BUILDING (for review)
- **Only reads gather, not changes:** a change whose key has expired is in doubt, and a group would
  have spread one person's decision across several asks. Waiting is what needs to run side by
  side; changes are quick and stay one at a time. `load` refuses any other kind.
- **No snapshot format change:** `rA` holds the asks until they are answered, so a saved run
  rebuilds its group from the `GATHER` and its register, as it rebuilds a single wait from the
  `EFFECT`. Restore checks the register holds asks the instruction could make.
- **One fault for a bad ask,** `BadAsk(effect, index, params, what it holds)`, in place of
  `NotAnArray` and `WrongArgs` for elements; `WrongAnswers(wanted, got)` for `resume_all`, and
  `TooBig` if the answers would nest over 32 deep.
- **`Vm.stopped()`** gives the stop a waiting run is at (a single wait or a group), used wherever a
  restored run was re-stopped with `request()`, so a group is never mistaken for its first ask.
- **`vm.la` stays under 500 lines** by moving the arithmetic instructions' work to `numbers.step`,
  the string and comparison instructions' to `text.step`, and the label bookkeeping after each
  instruction to `Tracker.ran`, as `compound.step` already did for arrays and records.
- **The non-consecutive places test is gone:** places are derived from the instruction and
  `asked`, so they can't be inconsistent; restore checks the asks instead.

## CALLS MADE IN DISCOVERY (for review)
- **Stop with several requests, not threads:** keeps replay deterministic and the VM
  single-stacked. Stackful fibers are the path if branches ever need their own follow-ups.
- **One effect per group:** the shared deadline then comes from the effect's existing timeout.
- **Wait for all, or the deadline:** answers that came are kept; those that didn't come are
  refusals in the array.
- **At most 64 asks;** an empty gather doesn't stop.
- **No irreversible effects in a group,** so in-doubt sends stay one at a time.
- **`Waiting.intents` replaces `intent`:** one shape for single and group waits, so hosts can't
  forget the rest of a group.
- **The simulator refuses groups in this PRP,** ending `Stuck`, so no report is ever silently
  wrong. It learns them in the next PRP.
