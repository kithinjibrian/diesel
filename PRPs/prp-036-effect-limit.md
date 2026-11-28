## FEATURE: The simulator ends a run that asks too many effects, and calls it a broken rule

## OBJECTIVE
A program that never stops asking no longer hangs the simulator:

```
.effect status 1 read
.function main 0 2
again:
    LOADK   r0, 8812
    EFFECT  r0, status        ; waits for "shipped", which never comes
    LOADK   r1, "shipped"
    EQ      r1, r0, r1
    JMPF    r1, again
    RETNIL
```

```
$ lughac run examples/simulate.la -- loop.dasm 300
seed 0 breaks a rule:
  the run asked 500 effects without ending; with no faults it does too
```

Today that program runs for ever under `simulate.run`, `explore` and the grader. Round 10 found it
when a reference program kept retrying a payout refused as stale. The grader had to be killed after
15 minutes.

## CONTEXT
- Read first:
  - decision 24 (the simulator and its rules);
  - `src/sim_host.la` (`drive`), `src/sim_rules.la` (`repeated`, `broken`, `repaired`),
    `src/simulate.la` (`Config`, `Report`).
- Changes:
  - `src/simulate.la`: `Config.max_effects`, set to 500 by `every_fault`, kept by `no_faults`;
    `Report.runaway`.
  - `src/sim_host.la`: `drive` stops a run whose next ask has a place at or past `max_effects`.
  - `src/sim_rules.la`: a runaway run breaks a rule.
- Tests: `test/simulate_test.la`.
- Depends on decisions 15–42, all resolved. Adds decision 43.

## REQUIREMENTS

### Must Do
- **`Config.max_effects: i64`:** the most places a run may ask. `every_fault()` sets 500, and
  `no_faults` keeps it.
- **The limit:** when `drive` reaches an ask whose place is at or past `max_effects` (for a group,
  any of its places), the run ends `Stuck("asked {max_effects} effects without ending")`, and
  `Report.runaway` is true. Nothing more is sent.
- **A broken rule:** a runaway run breaks "the run asked N effects without ending". This holds even
  when the run with no faults is a runaway too, since then the program never ends whatever happens.
- **Repairs:** `run_repair` and `explore_repair` go through `drive`, so they get the limit, and
  `repaired` reports the same rule.
- **Deterministic:** a place is the same in every history, so a seed still describes one history.
- **The example:** `max_effects=N` sets the limit. A value that isn't a positive integer is a usage
  error.

### Must NOT Do
- **No limit on instructions between effects.** A program that loops without asking anything
  still runs for ever, in the simulator and in the VM. Capping instructions changes the VM for real
  hosts too, so it is a separate question. On approval it goes into DECISIONS.md as OPEN: should
  the VM fault after too many instructions without a stop?
- **No limit in the real host.** A real run may wait on effects for months. Only the simulator,
  which is meant to finish, needs one.
- **No change to how places are counted.** Replays reach the same places, so the limit is reached
  at the same point whatever faults fell.

## DESIGN
- **Why places, not effects performed or loop turns:** a place is assigned once per ask, in the
  same order in every history. It is the one count crashes and replays can't change.
- **Why 500:** the tasks so far ask under 150 effects, polling included: a day's polling every 10
  minutes is 144. 500 leaves room and keeps a runaway seed to about 10 seconds (see below).
- **Why a broken rule even when the plain run is a runaway too:** today the rules compare a run
  with the same program run without faults. Two runaways would agree, and the report would say
  nothing was wrong.

## TESTS
- [x] `test/simulate_test.la`:
  - the looping program above ends `Stuck`, with `runaway` true and the rule broken, under no
    faults and under every fault;
  - `explore` over many seeds of it returns, with `first_broken` naming the rule;
  - a program that asks exactly `max_effects` effects and returns isn't a runaway, and one more is;
  - a group whose last place is past the limit stops the run before it is sent;
  - `no_faults` keeps `max_effects`;
  - a repair of a runaway program reports the rule.
- [x] Every existing simulator test passes unchanged.

## ACCEPTANCE
- [x] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [x] `lughac run examples/simulate.la -- loop.dasm 300` reports the rule (about 10 s a seed)
- [x] Every `public` item documented; CHANGELOG; CLAUDE.md (the simulate command's `max_effects`)
- [x] DECISIONS.md: decision 43, "The simulator stops a run that asks too many effects"; and the
      OPEN question on an instruction limit in the VM

## CHANGES MADE WHILE BUILDING (for review)
- **The default is 500, not 10 000 (your call):** timing showed one seed's cost grows much faster
  than its length: about 5 s at 250 effects, 11 s at 500, 50 s at 1 000, over 5 minutes at 2 000.
  At 10 000 a runaway would still hang for hours. The slowdown is the next PRP, after measuring
  where the time goes.
- **`--max-effects=N` on the command line, not `max_effects=N`:** `max_effects` is a valid effect
  name, and `NAME=INT` already sets an effect's answer.
- **The limit allows exactly `max_effects` effects** (places 0 to N - 1). The first boundary test had
  it one short.

## CALLS MADE IN DISCOVERY (for review)
- **Limit by place, 500 by default,** set in the config and from the command line.
- **A runaway breaks a rule,** even when the plain run is a runaway too.
- **The simulator only:** real hosts wait as long as runs need.
- **An instruction limit in the VM is left as an OPEN question,** not done here.
