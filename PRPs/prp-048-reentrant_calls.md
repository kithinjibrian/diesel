## FEATURE: An inline host function calls back into the script before it answers

## OBJECTIVE
A host `sort` asks the script how to compare, calling the script's function for each pair:

```
.host sort 2

.function main 0 5
    NEWARR  r0
    LOADK   r1, 3
    APPEND  r0, r1
    LOADK   r1, 1
    APPEND  r0, r1
    LOADK   r1, 2
    APPEND  r0, r1
    FUNC    r1, before
    PERFORM r0, sort            ; inline: the host sorts, calling before for each pair
    PRINT   r0
    RETNIL

.function before 2 4            ; whether r0 goes before r1; says each comparison
    LT      r2, r0, r1
    PRINT   r2
    RET     r2
```

```lugha
let b = Bindings.new().calling_back("sort", fun(args: Value[], mut script: Script): Value {
    // script.call(args[1], [x, y]) runs before to its end and gives Ok(what it returned)
    insertion_sort(args[0], fun(x, y) = script.call(args[1], [x, y]))
});
let mut vm = Vm.new(l, b)?;
vm.run();       // Done(nil); output: each comparison's true/false, then "[1, 2, 3]"
```

Today an inline host function only gets its arguments, and nothing can run the script while a run
is inside one.

## CONTEXT
- **Read first:**
  - decisions 45 (inline and yielding bindings), 53 (budgets), 56 (calls by name) and 57
    (callbacks);
  - the open question "Reentrant calls";
  - `src/bind.la`, `src/host_calls.la`, `src/vm.la`, `src/call_log.la`, `src/replay.la`.
- **New:**
  - `src/callback.la`: `Script` and `CallbackError`;
  - `src/execute.la`: the instruction dispatch, moved out of `vm.la` (see DESIGN);
  - `test/reentrant_test.la`; `examples/sort.dasm` and the example host's `sort`.
- **Changed:** `bind` (a third binding kind), `host_calls`, `vm`, `call_log` (format 5),
  `snapshot` (version 13),
  `replay`, `docs/DASM_GUIDE.md`.
- **Principles:**
  - **The VM holds mechanisms, the host holds policies:** whether to call back, how often, and
    what to answer when a callback fails are the host function's.
  - **Errors are values:** a callback's fault, wait or lack of budget comes back to the host
    function as a `CallbackError`, never a panic.
- **Decisions:** settles "Reentrant calls" by the user's choice: a callback may call inline host
  functions; a yielding one is an error to the host function.

## REQUIREMENTS

### Must Do
- **`Bindings.calling_back(name, f)`,** `f: fun(Value[], Script): Value`: runs inline as `inline`
  does, and is given a `Script` to call back with. `inline` is unchanged.
- **`Script.call(f, args) -> Result<Value, CallbackError>`:** runs function value `f` with `args`
  as a run of its own (as `Vm.calling_value`), on the same program and bindings, to its end, and
  gives what it returned.
- **A callback may call inline and calling-back host functions;** a yielding one ends it with
  `CallbackError.Waited(name)`.
- **`CallbackError`:**
  - `Call(CallError)`: `f` isn't a function, the arity is wrong, an argument is bad;
  - `Fault(RunError)`: the callback faulted;
  - `Waited(name)`: it reached a yielding host function;
  - `Budget`: it used up what was left of the run's budget;
  - `TooDeep`: callbacks already nest 16 deep.
- **Budget:** a callback's instructions count against the budget of the `run` or `resume` that
  made the outer call; running out ends the callback with `Budget`, since it can't pause.
- **Output:** what a callback prints joins the run's output where the outer call happened, in
  order, faulted callbacks' lines included.
- **The call log:** an inline call's record keeps the lines its callbacks printed, so replay,
  which answers inline calls from the log without running them, rebuilds the same output. Format
  5; format 4 logs are refused.

### Must NOT Do
- **No pausing inside a callback** (no waits, no budget stops): Lugha can't suspend a host
  closure halfway.
- **No access to the waiting run's frames or registers:** a callback is a run of its own.
- **No new instruction.** Saved runs change only to keep untaken inline calls' printed lines
  (version 13), by the user's choice while building.

## DESIGN
- **`vm.la` is at 499 lines,** so first a split, with no change in behaviour: the instruction
  dispatch (`step`, `perform`, `call`, `enter`, `ret`, `get`, `set`, `jump`, `base`, and the
  `Step` enum) moves to a new `src/execute.la` as free functions over the program, the run, the
  host calls and the output. `vm.la` keeps the VM's state, its constructors, `run`, `resume`,
  the loop and what saving reads; it should fall to about 390 lines.
- **`Script`** (in `callback.la`, which imports nothing above `stops`) wraps a closure that `vm.la`
  makes, since only `vm.la` can build a VM: it starts the callback with `Vm.starting`, the run's
  resolved bindings, the budget left and the nesting depth plus one, runs it, and hands back its
  result, lines and instructions used. `host_calls` passes the `Script` to the binding, and the
  VM adds the lines to its output and the instructions to what it has run.
- **`Logged` gains `printed: string[]`;** replay puts those lines in the output when it answers an
  inline call from the log.

## TESTS
- [x] `test/reentrant_test.la`:
  - the objective;
  - a callback calling an inline host function, and a calling-back one (nesting);
  - each `CallbackError`, and its sentence;
  - a callback's instructions use the run's budget;
  - a callback's prints, in order, survive a run rebuilt from its log;
  - a callback holding bound arguments.
- [x] `test/call_log_test.la`: a record's printed lines round-trip; format 4 refused.
- [x] The existing tests pass unchanged after the `execute.la` split.

## ACCEPTANCE
- [x] The objective gives the output shown; `examples/sort.dasm` runs with the example host.
- [x] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [x] Every `public` item documented; CHANGELOG, `docs/DASM_GUIDE.md`, TODO and DECISIONS updated.

## CALLS MADE IN DISCOVERY (for review)
- **Inline host functions inside a callback, no yielding ones,** by the user's choice.
- **A callback is a run of its own,** for the reason calls by name are: a script has no global
  state, so the waiting run's frames are never touched.
- **A new binding kind, `calling_back`,** so every existing `inline` closure keeps its type.
- **Budget shared, no pause:** a callback can't stop halfway, so running out is an error the host
  function sees, which still bounds a runaway callback.
- **Nesting at most 16 deep,** so host and script calling each other can't overflow the native
  stack.
- **Printed lines kept in the log,** because replay never reruns an inline call; the callback's
  own host calls aren't logged separately, since the outer call's answer is what replay needs.
- **The `execute.la` split now,** as the first step, since every part of this touches `vm.la`.

## CHANGES MADE WHILE BUILDING (for review)
- **Saved runs are version 13,** by the user's choice: a saved run's untaken inline calls keep
  their callbacks' printed lines, or a run rebuilt later would lose them.
- **`BindError` moved from `bind` to `stops`:** `bind` now names `Script`, whose errors hold
  `stops`' types, and `stops` imported `bind` for `BindError`, an import cycle. Four source files
  and three tests changed their import lines.
- **`execute.la` holds a `Machine`** (the run, the host calls, the output, and the instructions
  run), which the VM lends whole, since Lugha won't lend three of the VM's fields at once.
  `vm.la` ends at 419 lines; `execute.la` at 174.
- **The example is `examples/sort.la`,** a small host of its own, not a `sort` in
  `examples/host.la`, whose person answers every call by hand.
- **A deadline or started call can't be set on a calling-back host function,** as on an inline
  one, since it never waits.
- **Not done:** a callback's lines are lost when the host function then answers with a bad value
  (the run faults with `BadAnswer`).
- **Decision 58**; the open question on reentrant calls is closed.
