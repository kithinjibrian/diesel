## FEATURE: An effect declares how old the facts it rests on may be, and the journal won't send it on older ones

## OBJECTIVE
A refund rests on the order and on the manager's decision, which provenance already knows. The
refund declares how old each may be; if either is older when the journal records the refund, it
isn't sent, and the program looks again:

```
.effect order 1 read
.effect decision 1 read timeout 3 days
.effect refund 2 change identity 0 fresh order 1 hours fresh decision 7 days

look:
    LOADK   r0, 8812
    EFFECT  r0, order
    ...
    EFFECT  r1, refund
    REFUSED r2, r1
    JMPF    r2, done
    JMP     look              ; refused: stale: order was observed 2 days ago
```

## CONTEXT
- Read first: decision 28 (provenance) and 27 (time); THOUGHT_EXPERIMENTS.md section 5 (F16,
  F17); DURABILITY.md P12 and G8.
- `src/journal.la` is at 485 lines: this PRP first moves its byte format into
  `src/journal_bytes.la`, with no change in behaviour.
- Changes `src/program.la`, `src/stops.la`, `src/vm.la`, `src/asm_effect_line.la`, `src/load.la`,
  `src/fingerprint.la`, `src/disassembler.la`, `src/journal.la`, `src/simulate.la`,
  `src/sim_world.la`; adds `src/journal_bytes.la`, `test/fresh_test.la`,
  `examples/fresh_refund.dasm`.
- Depends on decisions 15–28, all resolved.

## REQUIREMENTS

### Must Do
- **The split, first,** with every test passing before anything is added.
- **Two forms of `fresh`,** after the kind, in any order with the other clauses:
  - `fresh NAME N UNIT`, once per name: what the effect rests on from effect `NAME` may be at most
    that old;
  - `fresh N UNIT`, at most once: anything else it rests on may be at most that old.

  `Effect`, `Request`, `Entry` and `Intent` gain `fresh: Fresh[]`, with `Fresh { effect: string,
  within: i64 }` and `effect` empty for the second form. `load` refuses a name that isn't an effect
  (`FreshUnknown(effect, named)`) and an effect naming itself (`FreshSelf(effect)`).
- **Entries record when they were answered** (`answered_at`): done, refused, timed out, answered
  from an identity, or stale.
- **`begin`, for a new effect only,** looks up each effect in `Request.depends`, finds when it was
  answered, and compares its age at `now` with the limit for its name, or the catch-all, or none.
  The first that is too old makes the new effect refused with the reason
  `stale: NAME was observed AGE ago`; `begin` returns `Answered` with that refusal and nothing is
  sent. Ages read in the largest whole unit: `2 days`, `90 minutes`, `5 seconds`.
- **Never on retries:** a pending effect found again after a crash, or sent again after an unknown
  reply, is never checked (F16).
- **The simulator's world** records when it answered each effect, and a new rule checks that no
  effect was first sent while something it rested on was older than its declaration allowed. Its
  test program looks again when refused as stale.
- **Formats:** journals become format 5; `fresh` is in the fingerprint.

### Must NOT Do
- **No automatic re-observing:** the program decides what to look at again.
- **No limits for effects that declare none:** without a `fresh` clause, nothing is stale.
- **No freshness for the program's own constants:** only answers have ages.

## DESIGN
- **Why the journal and not the program:** during recovery the program is rightly handed its own
  past; only the journal knows when each answer was recorded and what time it is now (F17).
- **Why a refusal:** the effect hasn't happened, so a refusal is exactly true, and the program knows
  what to look at again. Under decision 26 a refused identity may be tried again with a new
  attempt key.
- **Per-effect limits and a catch-all:** an order's state goes stale in an hour, a manager's
  approval in a week; the catch-all covers anything else the effect turns out to rest on, which
  provenance may find without anyone having thought of it.

## TESTS
- [ ] `test/fresh_test.la`: fresh enough, sent; too old by name, refused with the reason, nothing
      sent; too old by the catch-all; an effect it rests on through a branch, not an argument; a
      pending effect after a crash and a resend after unknown, not checked; the newest observation
      after looking again lets it through; `FreshUnknown`, `FreshSelf`; reading and printing both
      forms; the ages in reasons.
- [ ] `test/simulate_test.la`: the looking-again refund under outages, 300 seeds, no broken rule;
      a journal that skips the check is caught (by hand, not kept).

## ACCEPTANCE
- [ ] `examples/fresh_refund.dasm`, by hand with `DIESEL_NOW`: a refund after a two-day gap is
      refused as stale, the program looks at the order again, and the refund goes through.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated
- [ ] DECISIONS.md: a decision for freshness.

## CALLS MADE IN DISCOVERY (for review)
- **Per-effect limits plus an optional catch-all,** written `fresh NAME N UNIT` and `fresh N UNIT`.
- **Any effect's answer has an age,** not only reads': a write's result can be relied on too.
- **The first stale dependency is the one named** in the refusal.
- **Only first sends are checked;** retries repeat a decision already made.
