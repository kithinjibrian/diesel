## FEATURE: A host gives a script a budget of instructions, and the run pauses when it is used up

## OBJECTIVE
A script that loops without stopping runs for ever today:

```
.function main 0 1
again:
    JMP     again
```

With this PRP, a host gives the VM a budget, and the run pauses when it is used up:

```lugha
let mut vm = Vm.new(l, b)?;
vm.set_budget(Some(10_000));      // at most 10,000 instructions per run or resume
match vm.run()? {
    .Budget => ...,               // paused: vm.run() carries on with a fresh 10,000, or drop it
    .Call(c) => ...,
    .Done(v) => ...,
}
```

With the example runner, which never carries on:

```
lughac run examples/run.la -- --budget 1000 examples/forever.dasm
examples/forever.dasm: ran 1000 instructions without stopping
```

`examples/count.dasm`, which needs fewer, runs as before under the same budget.

## CONTEXT
- **Read first:**
  - the open question "A limit on instructions between stops";
  - decisions 45, 49 and 51;
  - `src/vm.la` (`run`, `resume`, `go`), `src/stops.la`, `src/snapshot.la`, `src/runner.la`.
- **New:** `examples/forever.dasm`; `test/budget_test.la`.
- **Changed:**
  - `stops`: `Stop.Budget`;
  - `vm`: `set_budget`, the count in `go`;
  - `snapshot`: refuses to save a run paused on its budget;
  - `runner`: `run_within`, and `Failure.OverBudget`;
  - `host`, `replay`, `runner`: their matches on `Stop`, which never see `Budget` since they set
    no budget;
  - `examples/run.la`: `--budget N`;
  - `docs/DASM_GUIDE.md`.
- **Principles:**
  - **The VM holds mechanisms, the host holds policies:** the VM counts and pauses; whether to
    carry on, and how often, is the host's.
  - **Errors are values:** a paused run is a stop, not a fault; a host that won't carry on makes
    its own error.
- **Decisions:** settles the open question "A limit on instructions between stops" as a new
  decision. Depends on 45 and 51, both resolved.

## REQUIREMENTS

### Must Do
- **`vm.set_budget(budget: Option<i64>)`:** `Some(n)` lets each `run` or `resume` run at most `n`
  instructions; `None` (the default) sets no limit. A budget below 1 is taken as 1, so every call
  runs at least one instruction. It may be changed between stops.
- **Pausing:** when a `run` or `resume` has run its budget and the program has neither returned,
  waited on a yielding host call nor faulted, it returns `Ok(Stop.Budget)`. If the last
  instruction of the budget returns, waits or faults, that wins.
- **Carrying on:** `run()` after a `Budget` stop carries on where the run paused, with the budget
  counted afresh. `resume(v)` after one is `NotWaiting`, leaving the VM unchanged.
- **What counts:** every instruction the VM executes, in any frame, handlers' clauses and resumed
  continuations included. An inline host call counts as its one `PERFORM`.
- **`snapshot.save`** of a run paused on its budget is `Fault.Unsaveable("the run paused on its
  budget, between host calls")`: a host carries it on to its next host call to save it.
- **`runner.run_within(text, n)`:** runs as `run_text` does with budget `n`, and a pause is the
  failure `OverBudget(n)`: "ran {n} instructions without stopping".
- **`examples/run.la --budget N FILE`.**

### Must NOT Do
- **No default budget:** a VM without one runs as today.
- **No change to the formats of saved runs or call logs,** and no budget in the `host` library's
  steps yet: a later PRP if a host needs it.
- **No count of instructions over a whole run,** and no time limit: a host keeps those itself,
  counting the pauses or watching its clock.

## DESIGN
- **`Vm`** gains `budget: Option<i64>` and `paused: bool`. `go` counts the instructions of one
  call in a local, so nothing about the count is saved or compared.
- **`paused`** is set when `go` returns `Budget` and cleared when it starts; `run` accepts a paused
  VM as it does a fresh one. `is_waiting` stays false while paused.
- **`snapshot.save`** checks `paused` first.
- **`host`, `replay`, `runner.run_text`:** a `Budget` stop, which they can't get, carries on with
  `run`, the meaning of no budget, rather than a branch that can't be reached.

## TESTS
- [x] `test/budget_test.la`:
  - a loop that never stops pauses after exactly `n` instructions, and again after `n` more;
  - a program that needs fewer instructions ends as without a budget;
  - output printed before a pause is kept, and the run carried on to the end gives the same output
    and result as one without a budget;
  - a program whose `n`th instruction returns gives `Done`, not `Budget`;
  - a host call reached within the budget stops as `Call`; `resume` counts afresh;
  - instructions in a handler's clause and a resumed continuation count;
  - an inline host call counts as one instruction;
  - `resume` after a pause is `NotWaiting`, and the VM carries on with `run` afterwards;
  - a budget below 1 runs one instruction per call;
  - `set_budget(None)` after a pause lets the run finish;
  - saving a paused run is `Unsaveable`; carried on to its host call, it saves;
  - `runner.run_within` gives `OverBudget(n)` and its sentence, and runs a short program as
    `run_text` does.

## ACCEPTANCE
- [x] The objective's commands give the output shown.
- [x] The formats of saved runs and call logs are unchanged.
- [x] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [x] Every `public` item documented; CHANGELOG, `docs/DASM_GUIDE.md`, TODO, DECISIONS and
  CLAUDE.md's commands updated.

## CALLS MADE IN DISCOVERY (for review)
- **A pause, not a fault,** by the user's choice.
- **The budget counts per `run` or `resume`,** as the open question puts it, "between stops": a
  host sees every pause and decides each time; a total over the run is a sum the host can keep.
- **No budget by default,** so nothing that runs today changes; a budget is the host's policy.
- **Below 1 is taken as 1,** as the frame limit is: every call makes progress, so a host
  carrying on in a loop can't spin without running the script.
- **Instructions, not time:** counting is deterministic, so a run paused and carried on behaves
  exactly as one never paused, and replay is unaffected.
- **A paused run can't be saved yet:** a saved run is one waiting at a call or not started, and a
  third kind would change the format. Carrying on to the next call costs at most what the script
  would run anyway.
- **The runner fails on a pause** (`OverBudget`): it is a host that answers nothing and never
  carries on, which is what `--budget` on the command line wants.
- **`host` and `replay` carry on through a `Budget` they can't get,** rather than a dead branch.

## CHANGES MADE WHILE BUILDING (for review)
- **`vm.la` split, as approved mid-way:** the end of a call (`ret`'s frame work, now
  `effects.leave`) and reading a call's arguments (`effects.args`) moved to `effects.la`, which
  already starts calls. `vm.la` ends at exactly 500 lines, not the 485 estimated; the next change
  to it will need another split.
- **`runner.run_text` doesn't carry on through a `Budget`:** it shares `run_with` with
  `run_within`, and with no budget set the VM never pauses, so the arm only ever sees a budget.
  `host` and `replay` carry on, as designed.
- **`runner.run_within` takes a budget below 1 as 1,** as the VM does, so `OverBudget` names the
  budget actually run. The example runner refuses `--budget` below 1 as wrong arguments.
- **Two test helpers** (`test/vm_test.la`, `test/calls_test.la`) gained a `Budget` arm, since
  they match `Stop` in full.
- **Decision 53** settles the open question "A limit on instructions between stops".
