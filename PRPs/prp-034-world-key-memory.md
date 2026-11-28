## FEATURE: The simulator's world forgets keys when the scenario says, not when the program says

## OBJECTIVE
A scenario can say how long a service really remembers a key, and a program that claims longer is
caught:

```
.effect refund 2 change identity 0 keys 30 days      ; the program believes 30 days
```

```
let mut c = simulate.every_fault();
c.remembers["refund"] = 24 * HOUR;                     // the provider forgets after a day
let s = simulate.explore(program, 300, c);
// first_broken: "refund (key …) was performed 2 times": a retry after a two-day outage
// carried a key the provider had forgotten.
```

```
$ lughac run examples/simulate.la -- refund.dasm 300 keys.refund=86400
```

Today the world remembers a key for as long as the effect **declares** (`keys N UNIT`), or for ever
if it declares nothing. So the simulator judges a program against the program's own claim, and a
wrong claim can never fail. Round 9 found this: round 5's diesel `amount` programs declared 7 and
30 days for a refund, and passed. The Python world, which forgets after a day, would have refunded
twice.

## CONTEXT
- Read first:
  - decision 27 (key lifetimes), decision 24 (the simulator), decision 39 (scripted answers);
  - `src/sim_world.la` (`reply`: where a key is remembered), `src/simulate.la` (`Config`),
    `examples/simulate.la` (arguments);
  - EXPERIMENTS.md, round 9, "diesel's simulator checks a program against its own claims".
- Changes:
  - `src/simulate.la`: `Config.remembers`, set in `every_fault`, kept by `no_faults`;
  - `src/sim_world.la`: `reply` takes the world's lifetime from the config when it has one;
  - `examples/simulate.la`: `keys.NAME=SECONDS`.
- Tests: `test/simulate_test.la`.
- Depends on decisions 15–40, all resolved. Adds decision 41.

## REQUIREMENTS

### Must Do
- **`Config.remembers: Map<string, i64>`:** for each effect, by name, how many seconds the other
  side remembers a key. `every_fault()` starts it empty, and `no_faults` keeps it.
- **The world uses the scenario's lifetime when it has one:**
  - A key first seen at `t` is remembered while `now <= t + remembers[effect]`. After that it is
    new, and the effect is done again.
  - This holds whatever the effect declares: a longer `keys`, a shorter one, or none.
- **An effect the scenario doesn't name behaves as today:** remembered for its declared `keys`, or
  for ever without one. Every existing simulator test passes unchanged.
- **No new rule:** an effect done twice because its key was forgotten already breaks "performed
  more than once".
- **The example:** `keys.NAME=SECONDS` sets `remembers[NAME]`. A malformed one, such as a missing
  name, a value that isn't an integer, or a negative value, is a usage error, never a panic.

### Must NOT Do
- **No change to the host, the journal or `keys N UNIT`.** The program's declaration still decides
  what the host retries. Only the simulated world stops believing it.
- **No default lifetime for unnamed effects.** Choosing one, such as a day, would change what
  every existing scenario means. A scenario that cares names the effect.
- **No lifetimes for reads or irreversible effects:** the world never remembers their keys, as
  today. An entry for one is ignored.

## DESIGN
- **One line in `reply`:** where `remembered` is worked out, the lifetime becomes
  `c.remembers.get(i.effect)` if present, else `i.keys`, with 0 meaning for ever, as now.
- **Why from the scenario:** the simulator stands in for the world, and how long a payment
  provider remembers a key is a fact about the provider, not about the program. A program's `keys`
  is what it believes. The simulator exists to catch a belief that is wrong.
- **Why per effect name:** scenarios already script answers and refusals by name (`scripts`,
  `refuse`).

## TESTS
- [x] `test/simulate_test.la`:
  - **Over-declared:** a refund declared `keys 30 days`, in a world that remembers a day, under
    lost replies and outages, is done twice for some seed. The rule breaks, naming the refund.
  - **Declared right:** the same program declaring `keys 24 hours` in the same world breaks no
    rule over 300 seeds. Past the day, a retry is in doubt instead.
  - **Undeclared:** a refund with no `keys`, in a world that remembers a day, is done twice for
    some seed.
  - **Unnamed effect:** a program whose effect the scenario doesn't name behaves as before: the
    same report for the same seed with and without an unrelated `remembers` entry.
  - **`no_faults`** keeps `remembers`.
- [x] Every existing simulator test passes unchanged.

## ACCEPTANCE
- [x] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [x] `lughac run examples/simulate.la -- F.dasm 300 keys.refund=86400` finds the double refund in a
      program declaring `keys 30 days`, and none in one declaring `keys 24 hours`
- [x] Every `public` item documented; CHANGELOG and CLAUDE.md (the simulate command) updated
- [x] DECISIONS.md: decision 41, "The simulator's world forgets keys when the scenario says"

## AFTER THIS PRP (experiment work, not in it)
- Regrade earlier rounds' diesel programs with the services' real lifetimes in the graders'
  scenarios. Stripe remembers keys for 24 hours, as `batch` and `kinds` say. `amount` doesn't say,
  so give it the Python world's day, so both arms face the same world.
- Report any result that changes in EXPERIMENTS.md, against the round it corrects. The expected
  change is round 5's diesel `amount`, 3 of 3 to fewer. Round 9's readings change with it.

## CHANGES MADE WHILE BUILDING (for review)
- **A lifetime from the command line must be a positive integer, with a name:** `keys.=5`,
  `keys.refund=-1` and `keys.refund=x` are usage errors. In the config, 0 would mean for ever, as a
  declaration's does, so the command line doesn't offer it.

## CALLS MADE IN DISCOVERY (for review)
- **The world's lifetime comes from the scenario, by effect name,** and falls back to the
  declaration. Existing scenarios keep their meaning; a scenario that knows better says so.
- **No default lifetime:** a guess for every unnamed effect would change every existing test.
- **No new simulator rule:** the existing "performed more than once" rule already catches it.
- **The host and journal are unchanged:** the declaration stays the program's belief, and only the
  simulated world is made independent of it.
- **CLI form `keys.NAME=SECONDS`,** beside the existing `NAME=INT` for answers.
