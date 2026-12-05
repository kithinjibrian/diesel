## FEATURE: A host calls a script's function by name, as a run of its own

## OBJECTIVE
A script defines a function for the host to call, which waits on the host like any run:

```
.host approve 1

.function main 0 1
    RETNIL

.function on_order 1 4          ; the order in r0
    LOADK   r1, "qty"
    GETF    r1, r0, r1
    PERFORM r1, approve         ; waits for the host's answer
    JMPF    r1, refused
    LOADK   r1, "id"
    GETF    r1, r0, r1
    STR     r1, r1
    LOADK   r2, "order "
    CONCAT  r1, r2, r1
    LOADK   r2, " approved"
    CONCAT  r1, r1, r2
    PRINT   r1
refused:
    RETNIL
```

From Lugha:

```lugha
let mut vm = Vm.calling(l, b, "on_order", [order])?;    // a run that starts at on_order
let stop = vm.run()?;                                    // .Call(approve), then .Done(nil)
```

With the example host, the call waits, is saved, and is carried on in another process:

```
lughac run examples/host.la -- call examples/orders.dasm w on_order '{"id": 7, "qty": 2}'
call 0 waits: approve(2); saved to w.log and w.run
lughac run examples/host.la -- answer examples/orders.dasm w 0 true
order 7 approved
finished
```

## CONTEXT
- **Read first:**
  - the open question "Calls from the host into the script";
  - decisions 45 and 47;
  - `src/vm.la`, `src/call_log.la`, `src/replay.la`, `src/restore_check.la`, `src/host.la`,
    `examples/host.la`.
- **New:** `examples/orders.dasm`; `test/host_calls_script_test.la`.
- **Changed:**
  - `vm`: `Vm.calling`, and `CallError`;
  - `call_log`: format 4, recording where the run started;
  - `replay`: starts where the log says;
  - `restore_check`: a run may start at any function;
  - `host`: `host.call`, `Refusal.Call`;
  - `examples/host.la`: the `call` command;
  - `docs/DASM_GUIDE.md`.
- **Principles:**
  - **The VM holds mechanisms, the host holds policies:** which function to call, and when, is
    the host's.
  - **Trust no input:** the host's name and arguments are checked before anything runs.
- **Decisions:** settles "calls from the host into the script" in the open question "The
  instruction set, still to settle", in part: calls by name, by the user's choice. Callbacks
  (function values handed to the host) and reentrant calls stay open there.

## REQUIREMENTS

### Must Do
- **`Vm.calling(l, b, name, args) -> Result<Vm, CallError>`:** a run ready to start at function
  `name` with `args` as its parameters, every other register `nil`. It runs, stops, resumes, takes
  a budget and saves exactly as a run from the entry does; `Done` holds what `name` returned.
- **`CallError`:**
  - `Binding(BindError)`, as `Vm.new` gives;
  - `NoFunction(name)`: no function has that name;
  - `Arity(name, takes, given)`: not as many arguments as it takes;
  - `BadArgument(name, why)`: an argument breaks a rule values keep, as an answer would.
- **The call log records where its run started:** `CallLog.start: Option<Start>`, `None` for the
  entry, `Start { name, args }` for a call. Format 4; logs of format 3 are refused.
- **Replay starts where the log says,** by name, so a run rebuilt from its log, or moved to a
  changed script, starts at the same function. A changed script with no function of that name, or
  one taking a different number of arguments, is a divergence at call 0.
- **A saved run may start at any function:** its first frame needn't run the entry; one not yet
  started has the start's arguments in its parameters, each a value a host may give, and `nil`
  elsewhere. The format of saved runs is unchanged.
- **`host.call(text, b, t, a, name, args, now) -> Step`:** as `host.start`, but starting at
  `name`; a `CallError` is `Refusal.Call`. `answer`, `tick` and `check` carry it on as any run.
  A saved run whose first frame doesn't run the function its log started is rebuilt from the log.
- **The example host:** `call PROGRAM RUN NAME [ARG…]`, each argument written as an answer is.

### Must NOT Do
- **No function values to or from the host** and no calling a function value: a later PRP.
- **No calls into a VM that is running,** from an inline host function or otherwise: a later PRP.
- **No change to the format of saved runs or to the VM's instructions.**

## DESIGN
- **`Vm.calling`** looks the name up in `Loaded`'s names, checks the count and each argument with
  `broken`, then builds the VM as `with_frame_limit` does with that function's frame and the
  arguments in its first registers.
- **`replay`** builds its VM with `Vm.calling` when the log has a start, `Vm.new` otherwise; a
  `CallError` is a divergence at call 0 naming it.
- **`restore_check`:** drops "its first frame doesn't run the entry function"; the fresh-run
  check becomes: one frame at `ip` 0, no output or calls, its parameters values a host may give,
  every other register `nil`.
- **`host`:** `start` and `call` share one function taking the start; the log is made with it.

## TESTS
- [x] `test/host_calls_script_test.la`:
  - a call returns its result; one with no arguments; one that prints;
  - a call that waits on the host, resumed;
  - each `CallError`, and its sentence;
  - a call saved before it starts, and while it waits, restores and finishes;
  - a call's run rebuilt from its log alone;
  - a call moved to a changed script; a changed script without the function diverges;
  - the objective through `host.call` and `host.answer`;
  - `Refusal.Call` for a bad name.
- [x] `test/call_log_test.la`: a start round-trips; a format 3 log is refused.
- [x] `test/restore_check_test.la`: a fresh run with a script-only value in a parameter is refused.

## ACCEPTANCE
- [x] The objective's commands give the output shown.
- [x] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [x] Every `public` item documented; CHANGELOG, `docs/DASM_GUIDE.md`, TODO, DECISIONS and
  CLAUDE.md's commands updated.

## CALLS MADE IN DISCOVERY (for review)
- **Calls by name first,** by the user's choice.
- **A call is a run of its own:** a script has no global state, so a call needs nothing from a
  paused run, and saving, replay and moving to changed code work for it unchanged.
- **The start goes in the call log, by name,** since the log is what rebuilds a run and moves it
  to a changed script, where a function's number may differ but its name is what the host called.
- **Exactly as many arguments as the function takes,** checked as a host's answers are.
- **Saved runs keep their format:** a run's first frame already says where it started; restore
  only stops insisting it is the entry.
- **`CallError` beside `BindError`,** since `Vm.new` already returns the binding error.

## CHANGES MADE WHILE BUILDING (for review)
- **`host.la` split,** by the user's choice: `Step`, `Waiting` and `Refusal` moved to a new
  `src/steps.la`, so callers import them from `diesel.steps`. `host.la` would have reached 522
  lines; it ends at 453. The tests and the example host changed their import lines.
- **`CallError` lives in `stops`,** beside the VM's other results, not in `vm.la`, which ends at
  495 lines.
- **`Loaded` gained `number_of(name)`,** to find a function by its name.
- **A restored run must start where its log started it** (`started_as_logged`), or the host
  library rebuilds it from the log, as for a run behind its log.
- **The test of a fresh run holding a script-only value** is in `test/host_calls_script_test.la`,
  not `test/restore_check_test.la`, beside the other call tests.
- **Three byte offsets in tests** moved by one, for the log's new start tag.
- **Decision 56**; the open question keeps callbacks and reentrant calls.
