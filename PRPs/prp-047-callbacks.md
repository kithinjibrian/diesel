## FEATURE: A script hands the host a function value, and the host calls it later

## OBJECTIVE
A script subscribes a closure; the host keeps it and calls it when something happens:

```
.host subscribe 1

.function main 0 2
    FUNC    r0, on_click
    LOADK   r1, "ok"
    BIND    r0, r1, 1           ; on_click with the button's label bound
    PERFORM r0, subscribe       ; the host keeps it
    RETNIL

.function on_click 2 3          ; the label, then the event
    CONCAT  r2, r0, r1
    PRINT   r2
    RETNIL
```

```lugha
let w = waiting(host.start(text, b, t, a, now));    // call 0 waits: subscribe(<function on_click>)
let f = w.call.args[0];                              // the host keeps f
host.answer(text, b, t, a, w.run, w.log, 0, Value.Nil, now);         // main finishes
host.call_value(text, b, t, a, f, [Value.Str(" clicked")], now);     // prints "ok clicked"
```

With the example host:

```
lughac run examples/host.la -- start examples/buttons.dasm w
call 0 waits: subscribe(<function on_click>); saved to w.log and w.run
```

Today `PERFORM r0, subscribe` faults: "a continuation or function was passed to host function
subscribe, but the host may not see one".

## CONTEXT
- **Read first:**
  - decisions 55 (function values) and 56 (calls by name);
  - the open question "Callbacks and reentrant calls";
  - `src/value.la`, `src/functions.la`, `src/bytes.la`, `src/restore_check.la`, `src/load.la`,
    `src/host_calls.la`, `src/vm.la`, `src/host.la`.
- **New:** `examples/buttons.dasm`; `test/callbacks_test.la`.
- **Changed:**
  - `value`: a function value names its function by **name**, not number;
  - `load`: `FUNC` must name a function with a name of its own; `Loaded` finds a function by name
    in a map;
  - `functions`, `vm`, `host_calls`: function values cross to the host, and come back checked
    against the program;
  - `bytes`, `snapshot` (version 12), `restore_check`: a function value saved by name; the call
    log may hold one;
  - `host`: `host.call_value`; `vm`: `Vm.calling_value`;
  - printing: `<function NAME>`;
  - `test/functions_test.la`, `test/saved_functions_test.la`, `docs/DASM_GUIDE.md`.
- **Principles:**
  - **Trust no input:** a function value from the host is checked against the program before the
    run sees it.
  - **Names survive a changed script,** as calls by name do (decision 56).
- **Decisions:** settles callbacks in the open question "Callbacks and reentrant calls", by the
  user's choice; amends decision 55's "never crosses to the host" and its function numbers.
  Reentrant calls stay open.

## REQUIREMENTS

### Must Do
- **A function value names its function by name.** `FUNC` records the name; `APPLY` finds the
  function by it. Two function values are equal when they name the same function and hold equal
  bound values, so a value recorded in a log still equals the one a changed script makes.
- **`load` refuses `FUNC` of a function without a name of its own** (none, or shared with
  another function): `Problem.Unnamed(f)`. The assembler always names functions, so only programs
  built by hand can meet this.
- **Function values cross to the host:** in a host call's arguments, in a host's answer, in an
  entry's or call's result, and as an argument to `Vm.calling`. `ToHost` remains for
  continuations only.
- **A function value from the host is checked against the program:** it names a function the
  program has, with no more arguments bound than it takes. Otherwise a host's answer is
  `BadAnswer` and a call's argument `BadArgument`, saying which.
- **`Vm.calling_value(l, b, f, args)`:** a run that starts at function value `f` with `args`: the
  same as `Vm.calling(l, b, name, bound ++ args)`, and logged so. `CallError.NotAFunction` when
  `f` isn't one; the errors of `calling` otherwise.
- **`host.call_value(text, b, t, a, f, args, now)`,** as `host.call`.
- **Bytes:** tag 9 is now the function's name, then its bound values. The call log may hold one;
  a saved run's are checked as before, by name. Snapshot version 12; call logs stay format 4,
  since no format 4 log holds tag 9.
- **Printing:** `<function NAME>`, which no longer depends on function numbering.

### Must NOT Do
- **No calls into a running VM** (reentrant calls): a later PRP.
- **No continuations to the host.**
- **No new instruction.**

## DESIGN
- **`Closure { name: string, bound: Value[] }`.** `Loaded` keeps `functions_by_name: Map<string,
  u16>`; `APPLY` and `BIND` look the name up (a name `load` made sure is there).
- **`functions.foreign(l, v) -> Option<string>`:** `broken(v)`, then every function value in `v`
  checked against `l`. `vm.resume`, `HostCalls.call` (inline answers) and `Vm.calling` use it
  in place of `broken`.
- **`value.script_only`** becomes true for continuations only (renamed `holds_continuation`
  again).
- **`Vm.calling_value`** unpacks `f` and calls `calling`; `host.call_value` calls `host.call`.

## TESTS
- [x] `test/callbacks_test.la`:
  - the objective, through `host.start`, `host.answer` and `host.call_value`;
  - `Vm.calling_value` with nothing bound, with some bound; `NotAFunction`; `Arity`;
  - a function value as an inline host function's argument and answer;
  - an answer naming a function the program lacks, or binding too many, is `BadAnswer`;
  - a host call holding a function value is logged and replayed; a run rebuilt from such a log;
  - a callback still works after the script changes so its function's number moves;
  - printing `<function NAME>`.
- [x] `test/functions_test.la`: the old `ToHost` and answer tests become crossing tests.
- [x] `test/function_programs_test.la`: `Unnamed` for a `FUNC` of a nameless or shared-name
  function.
- [x] `test/saved_functions_test.la`: by-name bytes; a name the program lacks refused.

## ACCEPTANCE
- [x] The objective gives the output shown.
- [x] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [x] Every `public` item documented; CHANGELOG, `docs/DASM_GUIDE.md`, TODO and DECISIONS updated.

## CALLS MADE IN DISCOVERY (for review)
- **Callbacks first,** by the user's choice.
- **Function values name their function by name,** everywhere, not only at the boundary: one
  representation, equal across a changed script, and a log needs no program to read one. The
  price is a map lookup per `APPLY` and `BIND`.
- **`FUNC` needs a name of its own,** so every function value can be found again by name.
- **Calling a function value is calling its name with the bound values first,** so the call log's
  start needs nothing new.
- **Prints as `<function NAME>`,** since the name is now what the value is.
- **Snapshot version 12** for the changed tag 9; call logs keep format 4.
- **`vm.la` is at 495 lines:** the checks go in `functions.la`, and `vm.la` only swaps a call to
  `broken` for `functions.foreign` and adds `calling_value` (about 12 lines). If it passes 500, I
  stop and propose a split.

## CHANGES MADE WHILE BUILDING (for review)
- **The host-call checks went into `functions.la`** (`callable`, `unpacked`, beside `foreign`),
  and `Vm.calling` and `Vm.calling_value` only build the run: with them inline, `vm.la` reached
  515 lines; it ends at 499. `host.call_value` uses `unpacked` too.
- **A deadline's answer** (`timers.check`) is checked with `foreign` as well, since it reaches the
  run as a host's answer does.
- **`Loaded.number_of` reads the new name map,** which keeps the first function when two share a
  name, as before; `load.la` ends at 497 lines.
- **A function value binding a continuation** still can't go to the host: `holds_continuation`
  looks inside bound values.
- **Tests changed:** the fresh-call test in `test/host_calls_script_test.la` now plants a
  continuation, since a function value may be a host's value; the call-log test reads a function
  value and refuses a continuation; the `ToHost` sentence in `test/handlers_test.la` is reworded.
- **`examples/adder.dasm`'s comment** prints `<function add>`.
- **Decision 57**; the open question keeps reentrant calls.
