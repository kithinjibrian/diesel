## FEATURE: An effect's reply is done, not done or unknown, and only the first two ever reach the program

## OBJECTIVE
A host tells the journal what the world replied, not just a value, and the rules that agents got
wrong are kept by the machine:

```
.effect refund 2 change identity 0
.effect email 2 irreversible doubt skip    ; if in doubt, take it as not sent, and say so

.function main 0 4
    LOADK   r0, 8812
    LOADK   r1, 400
    EFFECT  r0, refund
    REFUSED r2, r0              ; was it refused?
    JMPF    r2, refunded
    PRINT   r0                  ; prints: refused: card expired
    RETNIL
refunded:
    ...
```

- **Done(value):** it happened; the program gets the value.
- **NotDone(reason):** it certainly didn't happen; the program gets a refusal, a new kind of value
  it can test with `REFUSED`. Nothing is sent again.
- **Unknown:** the host can't tell, as with a timeout or Stripe's replayed 500. It is never
  treated as not done: a keyed effect is sent again with the same key; an irreversible one
  follows its declared doubt policy.

## CONTEXT
- Read first: DURABILITY.md P5, P24 and L5; THOUGHT_EXPERIMENTS.md F4 and method 4 (two of three
  agent-written programs read a replayed 500 as "no money moved"); decisions 19, 21, 22 and 24.
- `src/asm_reader.la` is at 479 lines: this PRP first moves the reading of `.effect` lines into a
  new `src/asm_effect_line.la`, with no change in behaviour.
- Changes `src/value.la`, `src/instr.la`, `src/vm.la`, `src/text.la`, `src/bytes.la`,
  `src/program.la`, `src/load.la`, `src/fingerprint.la`, `src/journal.la`, `src/host.la`,
  `src/replay.la`, `src/simulate.la`, `src/disassembler.la`, `examples/host.la`.
- Depends on decisions 15–25, all resolved. Key lifetimes, which need a clock, are the time PRP.

## REQUIREMENTS

### Must Do
- **The split, first,** with every test passing before anything is added.
- **A refusal value:** `Value.Refused(string)`, the reason. Its kind is `refusal`; it prints as
  `refused: {reason}`; like every value but `false` and `nil`, it is true, so a program must test
  for it, not trip over it.
- **`REFUSED rA, rB`** (opcode 25, ABC, `C` unused): `rA` = whether `rB` is a refusal.
- **`Reply`** in the journal: `Done(Value)`, `NotDone(string)` or `Unknown`.
- **`journal.finish(seq, reply)`** replaces `finish(seq, value)` and returns what to do next:
  - `Done(v)`: recorded; `Resume(v)`;
  - `NotDone(reason)`: recorded as refused; `Resume(Refused(reason))`;
  - `Unknown`: nothing recorded. For `read`, `set` and `change`: `SendAgain(intent)`, with the
    stored key and arguments. For `irreversible`: as its doubt policy says (below).
- **Entries** gain a third state, `Refused(string)`: final, like `Done`. `begin` answers a refused
  entry with `Answered(Refused(reason))`; an identity whose earlier use was refused is **not**
  answered from it, since nothing happened: the new use is sent.
- **A doubt policy per irreversible effect,** declared after the kind: `doubt ask` (the default: a
  person decides; the host shows it in doubt) or `doubt skip` (taken as not sent: recorded as
  refused with the reason `in doubt`, and the run goes on). `load` refuses a doubt policy on any
  other kind (`DoubtOnKeyed(name)`), since those are sent again instead. An irreversible effect
  found pending after a crash follows the same policy.
- **Formats:** a refusal is value tag 5 (saved runs format 4); entries' refused state and the
  doubt policy are saved (journals format 3); the doubt policy is in the fingerprint.
- **The host:** `answer PROGRAM RUN SEQ VALUE` also takes `refused REASON` and `unknown`. An unknown
  reply leaves the effect waiting and says so; a run whose irreversible effect has `doubt skip` goes
  on.
- **The simulator** gains two faults: a refusal (the service declines and does nothing) and an
  unknown reply (the service may or may not have done it, and the host is told neither). Its rules
  add: no effect whose reply was unknown is ever treated as not done unless its policy is `skip`,
  and then it is reported in doubt.

### Must NOT Do
- **No mapping of raw service replies** (HTTP codes, error bodies) to `Done`, `NotDone` or
  `Unknown`: that belongs to whatever adapter calls the service, outside the VM.
- **No retry limits or lifetimes:** `SendAgain` may repeat for ever; a limit needs a clock.
- **No compensation:** `doubt` has two policies, not "undo".
- **No requirement that a program tests for refusals:** a language's type checker can demand it;
  the VM makes it possible.

## DESIGN
- **Why a value kind for refusals:** the program needs to tell "it was refused" from every real
  answer, and a value that can't be confused with any other answer is the smallest way, needing no
  second result register. Using a refusal in arithmetic or `CONCAT` already faults with
  `WrongKinds` or `NotAnInt`, so it can't be used by accident as a number.
- **Why unknown never reaches the program:** a program told "unknown" would have to decide whether
  to retry, which is exactly the decision agents got wrong. The journal makes it from the effect's
  kind.
- **Why refused identities aren't reused:** "one refund per order" means one refund that happened;
  a refused attempt left the order unrefunded, and a new decision to refund it must be free to try.

## TESTS
- [ ] `test/replies_test.la`: each reply on each kind; `REFUSED`; a refusal printed and used in
      arithmetic (`NotAnInt`); an unknown keyed reply sent again with the same key and arguments;
      an unknown irreversible reply under `ask` (in doubt) and `skip` (refused, `in doubt`); a
      refused identity not reused; `begin` after a crash on a refused entry; `DoubtOnKeyed`.
- [ ] `test/asm_effects_test.la`: `doubt ask` / `doubt skip` read and print back; a bad policy.
- [ ] `test/host_test.la`: `refused` and `unknown` answers.
- [ ] `test/simulate_test.la`: refusals and unknown replies over 500 seeds, no broken rule; a
      journal broken to take unknown as not done is caught (by hand, not kept).
- [ ] Every existing test still passes with `finish` given `Reply.Done`.

## ACCEPTANCE
- [ ] The objective's program runs: refused, it prints `refused: card expired`; done, it goes on.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated
- [ ] DECISIONS.md: a decision for replies, refusals and doubt policies.

## CALLS MADE IN DISCOVERY (for review)
- **Three replies, one new value kind:** `Done`, `NotDone`, `Unknown`; only the first two reach a
  program, the second as a refusal value.
- **A refusal is true,** keeping decision 8's rule that only `false` and `nil` are false; `REFUSED`
  is how a program asks.
- **Two doubt policies, `ask` and `skip`,** for irreversible effects only; `ask` is the default so
  silence never means "assume it didn't happen".
- **A refused identity can be tried again;** a done one can't.
- **Key lifetimes wait for the clock,** in the time PRP.
