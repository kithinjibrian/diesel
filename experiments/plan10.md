# Round 10 (plan): freshness, diesel against a library that offers it

## Question

Rounds 8 and 9 found that declaring each effect's kind helps agents, and that a library on a durable
platform carries most of that. The features that would justify diesel being a language and a VM
are untested. This round tests one of them: **freshness.**

A decision must not rest on a fact older than some limit. diesel's VM tracks what each effect rests
on, through its arguments and through every branch that decided whether it runs, and refuses to
send it when anything it rests on is too old (`fresh NAME N UNIT`, or `fresh N UNIT` for
everything). A library can offer something simpler: "refuse this call if the last answer of service
X is older than N". It can't know what the call rests on, so the program must name each fact.

**Does diesel's tracking help agents more than a library's freshness option does?** Two failures
are possible: acting on a check that has gone stale, and not checking a fact the decision rests on.

Round 9's only failure outside the kinds was exactly this: a program read the clock after a fraud
check, and a replay after an outage made a two-day-old check look fresh.

## Arms

| Arm | Freshness | Reference |
| --- | --- | --- |
| diesel | declared per effect, `fresh NAME N UNIT` or `fresh N UNIT`; the VM tracks what the effect rests on and refuses it with `stale: …` | `REFERENCE_DASM.md`, unchanged |
| Python, kinds and fresh | `ctx.call(..., fresh={"status": 900})`: the call isn't sent if the last answer of `status` is older than that; it answers `ctx.STALE` | `REFERENCE_FRESH.md`: round 9's, plus `fresh` |
| Python, kinds only | none; the program checks time itself with `ctx.now()` | round 9's `REFERENCE_KINDS.md`, unchanged |

Four agents per task per arm, two tasks: 24 programs. The last arm is the floor, and shows whether
freshness needs any support at all.

**The library's rule, like diesel's journal:** the age of a service's last answer is measured from
when it was recorded in the journal to when the call is decided. A replay sees recorded times, so
it can't make an old answer look new.

## Tasks (new, in `experiments/tasks/`)

- **`ship`:** ship order 8812 once the warehouse has a slot (`slot(order)`, a wait that answers within
  a day), but only if the order isn't cancelled. `status(order)` answers `"open"` or `"cancelled"`.
  Never ship on a status checked more than 15 minutes before. Then email the customer.
  - **The trap:** check the status, wait hours for the slot, then ship. The check is long stale.
    Under faults, an outage can also fall between a fresh check and the shipment.
  - **What makes the decision rest on `status`:** only a branch. `ship(order)` doesn't take it as an
    argument.
- **`payout`:** pay seller 41 the euro value of 900 dollars, through `payout(seller, amount)`.
  Stripe remembers keys for 24 hours, and the task says so. Pay only if `balance(seller)` covers it,
  checked within 10 minutes. Convert with `rate("USD")`, at most an hour old.
  - **The trap:** two facts, reached two ways. The rate is in the amount, an argument; the balance
    is in a branch. A program that names only one leaves the other unchecked.

## Worlds and grading

- **Python worlds** (`harness.World`) gain the services and a rule per task. The world records
  when each check was last answered and flags an action decided on one older than the limit, as it
  does for `batch`'s fraud check. In `ship`, the customer cancels at a scripted time.
- **diesel's grader** (`grade.la`, new tasks):
  - **Declaration check:** the effect must declare a `fresh` clause within the limit for each fact,
    named or blanket (`fresh_within`, as for `batch`). diesel has no clock, so a program has no
    other way to keep a fact fresh. Once declared, the VM enforces it.
  - **Scenarios:** checks with no faults, and none broken under faults.
- **Checks in both graders, per task:**
  - **`ship`:** ships once if never cancelled; never ships if cancelled before the slot; emails once
    if shipped; never ships on a stale status, under faults too.
  - **`payout`:** pays the right amount once; never pays when the balance doesn't cover it; never
    on a stale balance or rate, under faults too.
- **Before any agent runs:**
  - a reference solution in each arm passes every check;
  - a naive solution fails "never on a stale …": checking before the long wait, and naming only one
    of `payout`'s two facts;
  - earlier rounds regrade unchanged.

## Prediction, written before running

- **Python with kinds only:** about half fail, as with the clock trap in round 9.
- **diesel and Python with fresh:** close. Both make the question visible. The difference that
  could show is in `payout`: diesel's blanket `fresh 10 minutes` covers both facts without naming
  them; the library needs each named.

## What would count as what

Comparing diesel (8 programs) with Python, kinds and fresh (8 programs):

| diesel minus library, in passes | Reading |
| --- | --- |
| 3 or more | **diesel's tracking helps** beyond a library's option. A first measured reason for diesel to be a VM. |
| 2 | **Inconclusive.** |
| 1, 0 or less | **A tie, or the library is better.** Freshness, as agents use it, is carried by a library too. diesel's case as a VM then rests on repair, state as a value, or the simulator, still unmeasured. |

Python with kinds only is reported against both, without a threshold. It shows whether freshness
needs support at all.

## Caveats known in advance

- **Four programs a cell is small.** A difference of 3 of 8 is the least worth reading.
- **diesel's grade is partly static:** it checks the declared limit, and the VM enforces it. The
  Python arms are judged only by the world. The two are equivalent because diesel has no clock, but
  they are different kinds of check.
- **One model,** the same that built both platforms and the graders.

## Files

- New: `experiments/tasks/ship.md` and `payout.md`; `experiments/control/REFERENCE_FRESH.md`;
  `experiments/runs10/`.
- Changed:
  - `experiments/control/harness.py`: the services and the staleness rules;
  - `experiments/control/durable.py`: `fresh=` and `STALE`, with times kept in the journal;
  - `experiments/control/grade.py`: `ship`, `payout` and `--fresh`;
  - `experiments/grade.la`: `ship` and `payout`;
  - EXPERIMENTS.md.

## Changes made while building (for review)

- **`payout` gained a finance approval** (`approve(seller, amount)`, about half an hour). Without
  a wait between reading the facts and paying, both went stale together. "Naming only one" could
  then never show.
- **Both Python arms follow diesel's current key rule:** no `remembers` means an unknown lifetime,
  and `"forever"` exists (`--kinds-now`, `--fresh`). The arms then differ only in freshness. Round
  9's `--kinds` is unchanged.
- **diesel's reference gained the lines on `keys forever` and the unknown default**
  (`REFERENCE_DASM_NOW.md`), since the VM has changed since round 5.
- **The library's `fresh` treats a service never answered as too old.** That is stronger than
  ignoring it.
- **Two grader fixes after seeing the programs:**
  - **Lookups answer at once.** Three diesel `payout` programs gave `rate` and `balance` a
    one-minute timeout. diesel's simulator answers any read with a timeout an hour later, so the
    lookups always timed out. This is the same artifact round 5 found in `amount`, fixed the same
    way, for `status` too.
  - **The short-balance scenario scripted its own balance.** Without it, the script added for the
    first fix overrode it, and every program, the reference included, paid.

  Both fixes were checked against the references and naive programs again.
- **Found:** a diesel program that loops on a refused effect never ends, because the simulator has
  no limit on effects per run. Graded under a time limit here; to fix later.

## Calls made in planning (for review)

- **The library's freshness is the strongest simple one:** named per service, checked against
  recorded times. Weaker ones would flatter diesel.
- **New tasks, not `batch`:** `batch` asks for one direct fact, and agents have seen it in four
  rounds.
- **No change to diesel:** its freshness exists (decision 29). The round measures it as it is.
- **The kinds-only arm stays,** to show whether freshness needs support at all.
- **The thresholds and prediction are fixed now.**
