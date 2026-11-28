## FEATURE: A key whose lifetime isn't stated is never trusted for a resend; `keys forever` says it is kept for good

## OBJECTIVE
A program that doesn't know how long a service keeps its keys no longer resends on a guess:

```
.effect refund 2 change identity 0                ; lifetime not stated: unknown
.effect tag 2 set identity 0 keys forever         ; our own store keeps keys for good
.effect payout 2 change identity 0 keys 24 hours  ; Stripe: 24 hours
```

After a crash or an unknown reply:
- `refund` isn't sent again. It is in doubt, and a person checks it by its key.
- `tag` is sent again with its key, at any time.
- `payout` is sent again within 24 hours of its first send, and is in doubt after.

```
$ lughac run examples/simulate.la -- refund.dasm 300 keys.refund=86400
300 seeds, … no effect repeated, none lost      ; was: refund performed 2 times
```

Today, leaving `keys` out means the key is kept for ever, so diesel resends at any time. That is
the assumption behind the double refunds the experiments found: round 2's diesel `amount` programs
gave no lifetime, and an outage outlived the provider's day.

## CONTEXT
- Read first:
  - decision 27 (key lifetimes), decision 41 (the world's key memory), decision 33
    (compensation);
  - EXPERIMENTS.md, "Correction: the same world for every arm";
  - `src/journal.la` (`unanswered`), `src/compensate.la` (the same rule for compensations),
    `src/asm_effect_line.la` (`keys`), `src/disassembler.la`, `src/load.la`,
    `src/sim_world.la`.
- Changes:
  - `src/program.la`: what `Effect.keys` means. 0 is unknown and -1 is forever; anything else must
    be positive.
  - `src/asm_effect_line.la`: `keys forever`.
  - `src/disassembler.la`: prints it.
  - `src/load.la`: refuses any other negative lifetime.
  - `src/journal.la` and `src/compensate.la`: an unknown lifetime is in doubt on any resend.
  - `src/sim_world.la`: the world keeps an unknown or forever key for good, unless the scenario
    says otherwise, as now.
  - `docs/DASM_GUIDE.md`.
- Tests: `test/keys_test.la` (new), and every existing test that relies on resending a set or
  change without a stated lifetime gets `keys forever`.
- Depends on decisions 15–41, all resolved. Adds decision 42, amending decision 27.

## REQUIREMENTS

### Must Do
- **The rule on a resend:** when a `set` or `change` was sent and its outcome is unknown, after a
  crash or an unknown reply:
  - with no `keys` clause, it is **in doubt**: it isn't sent again;
  - with `keys forever`, it is sent again with its key;
  - with `keys N UNIT`, it is sent again until N after its first send, and in doubt after, as
    today.
- **The first send is unchanged.** The rule decides only whether to send again.
- **Compensations follow the same rule** (`compensate.la`), as they do for lifetimes today.
- **`keys forever`** parses on a `set` or `change`. On any other kind it is refused, as `keys N UNIT`
  is. The disassembler prints it, so a program round-trips.
- **Load checks:** a lifetime is -1 (forever), 0 (unknown) or positive. Anything else is refused as
  bad bytecode, never a panic.
- **The simulator's world:** with no scenario entry, an unknown or forever key is kept for good, as
  an undeclared one is today. With a scenario entry (`keys.NAME=…`), the scenario decides.
- **Existing tests keep their meaning:** a test that relies on resending a set or change without a
  stated lifetime gets `keys forever` in its program, and passes unchanged otherwise. Tests about
  doubt and lifetimes are left alone.

### Must NOT Do
- **No new journal or snapshot format.** `keys` is already a signed integer in the journal and the
  fingerprint. A journal written before this reads its unstated lifetimes as unknown. That is the
  cautious reading: an in-flight effect becomes in doubt instead of being sent again.
- **No `keys unknown` keyword.** Leaving the clause out says it, and two ways to say one thing invite
  them to drift apart.
- **No change for reads or irreversible effects.** Reads are asked again freely, and irreversible
  effects are never sent twice.
- **No rewriting of past experiment programs.** They are records of what agents wrote. They still
  load, and those without a lifetime now behave more cautiously.

## DESIGN
- **Why unknown is the default and not forever:** the default should be the safe reading of
  silence. Silence about a key's lifetime was read as "kept for ever", the one reading that can do
  an effect twice. Read as "unknown", the worst a wrong silence can do is put a retry in doubt, and
  a person settles it by its key. The same lesson as rounds 8 and 9: the question that decides
  whether a retry is safe shouldn't have a dangerous answer by default.
- **Why `keys forever` exists:** some services do keep keys for good, such as a database keyed by
  identity or our own store. A program that knows this says so, and gets resends back.
- **Encoding:** `Effect.keys` and `Entry.keys` stay `i64`. 0 means unknown, so unchanged bytes
  are read cautiously, and -1 means forever.

## TESTS
- [x] `test/keys_test.la`:
  - an unknown lifetime: after an unknown reply, the journal says in doubt, not send again;
  - `keys forever`: the journal says send again, even years after the first send;
  - `keys 24 hours`: send again within the day, in doubt after, as today;
  - `keys forever` on a read, and on an irreversible effect, is refused by the assembler;
  - a program round-trips through the disassembler with `keys forever`;
  - `load` refuses a lifetime of -2;
  - a compensation with an unknown lifetime is in doubt on a resend; with `keys forever` it is sent
    again;
  - the simulator: a refund with no lifetime, in a world that keeps keys a day, breaks no rule over
    300 seeds (it was done twice before), and a run that hit doubt reports it.
- [x] `test/simulate_test.la`: "a key lifetime left undeclared is caught" becomes "a key lifetime
  left undeclared is in doubt, not repeated".
- [x] Every existing test passes, with `keys forever` added where a test relies on resending.

## ACCEPTANCE
- [x] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [x] `lughac run examples/simulate.la -- F.dasm 300 keys.refund=86400` breaks no rule for a refund
      with no lifetime
- [x] Every `public` item documented; CHANGELOG; `docs/DASM_GUIDE.md` (the `keys` clause and
      `keys forever`)
- [x] DECISIONS.md: decision 42, "A key whose lifetime isn't stated is never trusted for a resend",
      amending decision 27

## CHANGES MADE WHILE BUILDING (for review)
- **Only sets and changes:** the first version also put reads in doubt, since a read's lifetime is
  0 too. The rule now applies only to `set` and `change`, and a read is asked again as before. The
  simulator's gather and repair tests caught it.
- **`load.la` split:** the lifetime check took it to 503 lines, so its effect-declaration checks
  moved to `src/load_effects.la` (approved). `load.la` is at 399 lines.
- **`keys forever` on a read or an irreversible effect is refused by `load`, not the assembler,** as
  `keys N UNIT` already is (`KeysOnUnkeyed`).

## AFTER THIS PRP (experiment work, not in it)
- Regrade rounds 2 and 5. The diesel `amount` programs that declared no lifetime (round 2) should
  now pass the double-refund check. Those that declared 7 or 30 days (round 5) still fail: they
  stated a wrong fact, and no default can catch that.

## CALLS MADE IN DISCOVERY (for review)
- **Silence means unknown** (your choice): not sent again, in doubt.
- **`keys forever` to get resends back,** and no `keys unknown` keyword.
- **0 encodes unknown and -1 forever,** so no format changes, and old journals are read the
  cautious way.
- **Compensations follow the same rule,** since they share it today.
- **Tests that rely on resending get `keys forever`,** so each keeps testing what it tested.
