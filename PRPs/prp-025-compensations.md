## FEATURE: A run whose divergent past did something is repaired by compensating it first

## OBJECTIVE
The fixed program declares how to answer an effect the old code did wrongly, and a repair sends
that compensation before the fixed code takes over:

```
.effect refund 2 change identity 0 compensate reverse_refund
.effect reverse_refund 3 change            ; the refund's arguments, then its answer
```

```
$ lughac run examples/host.la -- repair examples/restock_fixed.dasm o
o diverges at effect 1: the run recorded refund(8812, 400), the new program asks refund(8812, 350)
repair: compensate effect 1 with reverse_refund(8812, 400, true);
        set aside effect 1, refund(8812, 400), answered true; effect 2, confirm(8812), not yet answered;
        then refund(8812, 350) waits
run again with --apply to repair it.

$ lughac run examples/host.la -- repair examples/restock_fixed.dasm o --apply
compensation for effect 1 waits: reverse_refund(8812, 400, true), key undo:refund/8812; saved to o.record

$ lughac run examples/host.la -- answer examples/restock_fixed.dasm o undo 1 true
effect 1 waits: refund(8812, 350), key refund/8812~1; saved to o.record
```

The new refund gets its own key, `refund/8812~1`, so the payments service doesn't take it for the
refund that was reversed.

## CONTEXT
- Read first: DURABILITY.md §7 and P14, P20, P23 (compensation, sagas); THOUGHT_EXPERIMENTS.md
  F11–F13, F26–F28; decisions 27 (keys and doubt), 31 (store), 32 (repair by setting reads aside).
- **The plan agreed in discussion:** repair in two PRPs; this is the second. It extends the plan
  of decision 32: entries that did something are compensated, then set aside like reads.
- `src/journal.la` is at 460 lines: compensations get their own module, `src/compensate.la`, which
  records and answers them in the journal. `src/host.la` is at 420: repairs for a host move to
  `src/host_repair.la`.
- Changes `src/program.la`, `src/asm_effect_line.la`, `src/load.la`, `src/fingerprint.la`,
  `src/disassembler.la`, `src/journal.la`, `src/journal_bytes.la`, `src/repair.la`, `src/host.la`,
  `src/runs.la`, `examples/host.la`; adds `src/compensate.la`, `test/compensate_test.la`,
  `examples/restock.dasm`, `examples/restock_fixed.dasm`.
- Depends on decisions 15–32, all resolved.

## REQUIREMENTS

### Must Do
- **Declaring:** `compensate NAME` after the kind of a `set`, `change` or `irreversible` effect,
  naming another declared effect. `load` refuses: on a `read` (`CompensateOnRead`), a name not
  declared (`CompensateUnknown`), the effect itself (`CompensateSelf`), a compensation that is a
  `read` (`CompensateIsRead`), and one whose arity isn't the effect's plus one
  (`CompensateArity`): it is given the effect's arguments, then its answer. The clause is in the
  fingerprint and prints back.
- **Planning** (`repair.plan`), for each entry from the divergence on:
  - a `read`, or an entry of any kind that was refused (it changed nothing): set aside;
  - a done `set`, `change` or `irreversible` entry whose effect the fixed program declares with
    `compensate`: compensated, then set aside;
  - a done one without a compensation: `NeedsCompensation(seq, entry)`, as now;
  - a pending one of those kinds: `NeedsAnswer(seq, entry)`, because it may or may not have
    happened, and compensating what didn't happen could do harm. Its answer comes first, by
    the host's `answer`, after a person checks.
  - `Repair` gains `compensations`: the intents to send, in reverse order of the entries they
    answer, as sagas do (the last thing done is undone first).
- **The compensations are effects like any other,** recorded in the journal's `compensations`
  (format 8) before they are sent, each with the place it answers and the key `undo:` and the
  key of what it answers (keys are never reused, so it is unique). A reply is recorded as for
  any effect: `Done` finishes it; `Unknown` sends it again with its key, or is in doubt past its
  key lifetime or for an irreversible one. A `NotDone` compensation is in doubt: the thing it
  answers is still done, and a person makes it right and answers it `true`.
- **The run waits until every compensation is done.** `apply` records them; the host gives them
  one at a time, as `Waiting` with `undoing: true` and the intent's `seq` the place it answers;
  `host_repair.answer_undo(text, journal, seq, reply, now)` (and `runs.answer_undo`) answers one,
  the run kept by its journal alone while they wait;
  after the last, the repaired run goes on. Answering the run's own effects while a
  compensation waits is refused (`Undoing(seq)`).
- **No freshness or trust checks on compensations:** they aren't the program's decisions; a person
  approved them with the repair.
- **The example host:** `answer PROGRAM RUN undo SEQ VALUE` (and `refused REASON`, `unknown`);
  a waiting compensation prints as `compensation for effect SEQ waits: …`.
- **`examples/restock.dasm` and `examples/restock_fixed.dasm`:** a refund of the order's amount,
  then a wait for the customer's confirmation; and the same with the bug fixed, keeping a 50
  restocking fee, its refund declaring `reverse_refund` as its compensation.

### Must NOT Do
- **No compensating a compensation,** and no `compensate` clause on a compensation is looked at.
- **No compensations in the simulator** yet: repairs need two programs, which it doesn't run.
- **No automatic answers to effects in doubt:** a pending entry stops the plan until it is answered.
- **No partial repairs:** every entry from the divergence on is answered by the plan, or none is.

## DESIGN
- **Why the fixed program declares compensations:** the repair runs against the fixed program, and
  whoever fixes the bug knows what the old code did wrong; the old program may be long gone.
- **Why the answer is an argument:** undoing usually needs what the effect returned (a refund's
  id), and the journal has it.
- **Why pending entries stop the plan:** compensating a refund that never happened would charge
  the customer. Its answer settles which, and the existing doubt rules already put it in front of
  a person when it can't be known.
- **Why the run waits for every compensation:** the fixed code may redo what was undone (a new
  refund of 350); doing it before the old one is reversed would refund twice for a while, or for
  good if the reversal then fails.
- **Why a refused compensation is in doubt rather than retried or skipped:** the wrong effect is
  still done; only a person can decide what makes it right.

## TESTS
- [x] `test/compensate_test.la`: the objective's plan, applied, with its compensation recorded
      and keyed; compensations in reverse order; a refused entry set aside without one; a done
      `change` without `compensate`: `NeedsCompensation`; a pending one: `NeedsAnswer`; the run
      waiting until the last compensation is done; answering the run while one waits: `Undoing`;
      `Unknown` sending it again with its key; `NotDone` in doubt; the new refund's key
      `refund/8812~1`; compensations saved and restored.
- [x] `test/load_test.la` or `test/asm_effects_test.la`: each `Compensate…` refusal; the clause
      prints back.
- [x] `test/repair_test.la`: still passes, sets and irreversible effects now `NeedsCompensation`
      only when undeclared.

## ACCEPTANCE
- [x] The objective's three commands work by hand.
- [x] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [x] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated
- [x] DECISIONS.md: a decision for compensations.

## CALLS MADE IN DISCOVERY (for review)
- **Compensations are declared in the fixed program,** as an effect given the original's
  arguments and its answer.
- **Refused entries of any kind are set aside freely;** they changed nothing.
- **A pending entry that may have acted stops the plan** until it is answered.
- **Compensations go in reverse order, all before the run goes on.**
- **A compensation's key is `undo:` and the key of what it answers.**
- **A refused compensation is in doubt,** for a person.
- **`irreversible` effects may declare compensations** (a correcting email); without one they
  can't be repaired.
