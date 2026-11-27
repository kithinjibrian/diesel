## FEATURE: The simulator repairs runs under failure, and checks the world ends as the fixed program would leave it

## OBJECTIVE
A run of the old program is stopped partway, repaired to the fixed one, and carried on, with
crashes, lost and unknown replies, torn run files and outages throughout, and the world is checked
afterwards:

```
$ lughac run examples/simulate.la -- repair examples/restock.dasm examples/restock_fixed.dasm 2 500 order=400
500 seeds, 1546 crashes, 299 lost replies, 161 torn and 160 lost run files, 102 outages: no effect
repeated, every compensation done once, the world as the fixed program leaves it
```

A repair that goes wrong is caught, with the seed that shows it. Reusing the old refund's key for
the new one, for instance:
`the world holds refund(8812, 400) reversed, but no refund(8812, 350), which the fixed program does`.

## CONTEXT
- Read first: decisions 32 and 33 (repair and compensations), 20 and 24 (the simulator's rules
  and faults); `src/simulate.la`, `src/sim_world.la`, `src/sim_rules.la`.
- **Why:** each core piece was tested in the simulator as it landed except repair, the newest and
  the one with the most steps a crash can fall between: planning, applying, each compensation,
  and the fixed run after.
- `src/simulate.la` is at 469 lines: the host loop for one effect moves to `src/sim_host.la`, so a
  run can be driven from any state, and repairs go in `src/sim_repair.la`.
- Changes `src/simulate.la`, `src/sim_world.la`, `src/sim_rules.la`, `examples/simulate.la`; adds
  `src/sim_host.la`, `src/sim_repair.la`, `test/sim_repair_test.la`.
- Depends on decisions 15–33, all resolved.

## REQUIREMENTS

### Must Do
- **`simulate.run_repair(old, fixed, at, seed, config): Report`** and
  **`simulate.explore_repair(old, fixed, at, seeds, config): Summary`**:
  1. the old program runs under faults until it asks effect `at`, the moment the fix is deployed;
     that effect isn't recorded;
  2. the host recovers from its disk, as after a crash, and plans the repair against the fixed
     program; it may crash before or after applying it, and a host after it plans again from
     what the disk holds;
  3. each compensation is sent under the same faults as any effect: a crash before sending or
     before recording its reply, a lost reply, an unknown reply; in doubt, a person checks the
     world and answers it, as `resolve` does for effects;
  4. the repaired run goes on under faults until it ends.
- **`Fits`:** the run moves to the fixed program by replay and goes on. **`NeedsCompensation`,
  `NeedsAnswer`:** the run ends `Stuck` with the plan's words; not a broken rule, since the plan
  said so before anything was sent.
- **The world remembers each key's call** (`refund(8812, 400)`), so the rules can compare what was
  done by what it was, not by key.
- **Rules for a repaired run,** on top of the existing ones (no keyed or irreversible effect done
  twice; no stale or steered sends):
  - every compensation in the journal was done exactly once;
  - **the world's net calls** match the fixed program's: the calls done, less each one a done
    compensation answers and the compensation itself, reads left out, equal the calls the fixed
    program does run from the start with no faults;
  - the run ends as that run does.
  As now, a run told of a skip in doubt, a timeout or a stale refusal may rightly end otherwise.
- **The example:** `simulate.la repair OLD FIXED AT [SEEDS]`; `simulate.la PROGRAM [SEEDS]` as
  before. Both take `NAME=INT` for the world's answer to an effect (the restock program needs the
  order's amount).

### Must NOT Do
- **No change to repair or compensations themselves;** if the simulator finds a bug in them, stop
  and say so.
- **No repairs at a random point:** `at` is given, so a failing seed names one history.
- **No races between hosts** in the simulator: still a later step.
- **No fallback to replay for an unreadable run file in the example host:** it stays in TODO.

## DESIGN
- **Why compare net calls, not keys:** a repaired run sends the new refund under a new key
  (`refund/8812~1`) where the fixed program run from the start uses `refund/8812`; what must match
  is what the world holds: the same refunds, of the same amounts, once each after reversals.
- **Why the fix is deployed before effect `at` is recorded:** the journal then ends answered, the
  state every repair in the examples starts from. A repair while an effect is pending is
  `NeedsAnswer`, which the tests cover without the simulator.
- **Why the host recovers from disk before planning:** a deploy is a restart; planning from the
  host's memory would hide a journal that wasn't saved.

## TESTS
- [x] `test/sim_repair_test.la`: the restock repair over 500 seeds breaks no rule, with crashes,
      lost replies, torn and lost runs and outages all happening; the same seed gives the same
      report; with no faults, the world holds the reversal and the 350 refund; a run that fits
      the fixed program just goes on; a plan needing a compensation ends `Stuck`, unbroken; two
      compensations, last done first, over 300 seeds; a reversal the world refuses is resolved by
      a person and done once.
- [x] By hand, not kept: a journal reusing the old key for the new refund; a repair that doesn't
      record its compensations; a compensation sent again under a new key; each caught by a seed.
- [x] `test/simulate_test.la`: every existing test still passes after the host loop moves.

## ACCEPTANCE
- [x] The objective's command runs clean, and each by-hand break is caught.
- [x] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [x] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated
- [x] DECISIONS.md: a decision for the repaired-run rules.

## CALLS MADE IN DISCOVERY (for review)
- **The fix is deployed when the run asks effect `at`,** given by the caller.
- **A repaired run is judged by net calls against the fixed program run from the start.**
- **A plan that refuses ends the run `Stuck`, not broken.**
- **The host loop moves to its own module** so a run can be driven from any state.
- **The example host's replay fallback stays in TODO,** as a separate small piece.
