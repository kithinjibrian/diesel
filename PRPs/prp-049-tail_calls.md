## FEATURE: A tail call replaces the frame that makes it, so recursion can loop in constant space

## OBJECTIVE
A sum written as recursion, run on a number far past the frame limit:

```
.function main 0 3
    LOADK   r0, 100000
    LOADK   r1, 0
    CALL    r0, sum
    PRINT   r0                  ; 5000050000
    RETNIL

.function sum 2 3               ; sum(n, acc): acc plus n, n-1, … 1
    LOADK   r2, 0
    EQ      r2, r0, r2
    JMPF    r2, more
    RET     r1
more:
    ADD     r1, r1, r0
    LOADK   r2, 1
    SUB     r0, r0, r2
    TCALL   r0, sum             ; replaces this frame
```

```
lughac run examples/run.la -- examples/sum.dasm
5000050000
```

With `CALL` and `RET` in place of `TCALL`, it stops at the 10 000-frame limit
(`CallStackOverflow`).

## CONTEXT
- **Read first:**
  - decision 55 (function values, `APPLY`);
  - the open question "The instruction set, still to settle" (tail calls);
  - `src/instr.la`, `src/load.la`, `src/effects.la`, `src/execute.la`, `src/functions.la`,
    `src/restore_check.la`, `src/host.la` (`started_as_logged`), the assembler and
    disassembler.
- **New:** `test/tail_calls_test.la`; `examples/sum.dasm`.
- **Changed:** `instr`, `load`, `effects`, `execute`, `functions`, `restore_check`, `host`,
  `docs/DASM_GUIDE.md`; tests naming the first unknown opcode.
- **Principles:**
  - **Take what real CPUs do:** a tail call is a jump into another function, reusing the frame.
  - **The program says what it means:** the compiler chooses a tail call; `CALL` keeps its exact
    meaning.
- **Decisions:** settles "tail calls" in the open question, by the user's choice: explicit
  instructions.

## REQUIREMENTS

### Must Do
- **`TCALL rA, f`** (opcode 39, ABx): reads `f`'s arguments from `rA` onwards, as `CALL` does,
  then ends the running function and starts `f` in its place.
- **`TAPPLY rA, n`** (opcode 40, ABC): calls the function value in `rA` with its bound arguments
  and the `n` from `rA+1`, as `APPLY` does, in the running function's place. `NotAFunction` and
  `Arity` as `APPLY`'s.
- **The new frame keeps the old one's place:** the register its result goes to, and the handler
  it runs under. A tail call inside a `HANDLE`'s body stays inside that handler; one from the
  entry's frame ends the run with what the new function returns.
- **No frame is added,** so a tail call never meets the frame limit. The window becomes the new
  function's size.
- **`load`:** checks `TCALL` and `TAPPLY`'s registers as `CALL`'s and `APPLY`'s; both end a
  function safely, as `RET` does, so neither needs anything after it.
- **Restore checks:** a frame above one paused after `CALL`, `HANDLE`, `RESUME` or `APPLY` may run
  any function, since a tail call may have replaced it; it keeps the place and handler that
  instruction gave it. A continuation's handled frame may run any function under its handler.
- **The host library:** a restored run whose first frame a tail call replaced still fits its log
  (`started_as_logged` compares only a run not yet started).
- **Assembler and disassembler:** `TCALL rA, name` and `TAPPLY rA, n`, printed back as written.

### Must NOT Do
- **No automatic tail calls:** `CALL` then `RET` stays two frames' worth, by the user's choice.
- **No change to saved runs' format or the call log's:** frames are as before; old saved runs
  still restore.
- **No tail form of `HANDLE` or `RESUME`.**

## DESIGN
- **`effects.replace(l, mut run, callee, args)`:** drops the running function's window, pushes
  `callee`'s at the same base with `args` in its first registers, and sets the top frame's
  function and `ip` 0, keeping `result` and `handler`.
- **`execute`:** `TCALL` reads its arguments, then `effects.replace`; `functions.apply` gains a
  `tail` flag for `TAPPLY`.
- **`restore_check.started`:** checks how `g` was started (its place and handler) but no longer
  which function it runs; `check_frames` already checks each frame's window against the function
  it runs.

## TESTS
- [x] `test/tail_calls_test.la`:
  - the objective; the same with `CALL` and `RET` overflows;
  - `TCALL` to a function with a bigger and a smaller window;
  - `TAPPLY` with bound arguments, past the frame limit; its `NotAFunction` and `Arity`;
  - a tail call inside a handler's body still reaches the handler, and a clause's tail call;
  - a tail call from the entry's frame ends the run with its result;
  - a run saved after tail calls, waiting on the host, restores and finishes, in `vm` and through
    the host library;
  - `load` takes a function ending in `TCALL` or `TAPPLY`, and refuses one reading past its
    window;
  - assembled and disassembled back.
- [x] Tests naming the first unknown opcode move to 41.

## ACCEPTANCE
- [x] The objective gives the output shown.
- [x] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [x] Every `public` item documented; CHANGELOG, `docs/DASM_GUIDE.md`, TODO and DECISIONS updated.

## CALLS MADE IN DISCOVERY (for review)
- **Explicit instructions,** by the user's choice.
- **Both `TCALL` and `TAPPLY`,** since function values are first-class: continuation-passing
  code and closures calling each other need the tail form of `APPLY` most.
- **The handler stays with the frame,** so `handle { return f() }` keeps `f` inside the handler
  and still runs in constant space.
- **Restore checks loosen** to what a tail call makes possible, and no further: places, handlers
  and windows are still checked.
- **`started_as_logged` checks only runs not yet started,** since a tail call may replace the
  first frame; the log's calls and waiting call still have to match the run's.
- **No snapshot version change:** frames hold what they held, and every run an older VM saved is
  one this VM could have made.

## CHANGES MADE WHILE BUILDING (for review)
- **Two old tests changed with the loosened checks:**
  - `test/restore_check_test.la`: a continuation's first frame under another handler is still
    refused, now because that handler has no clause for the operation, not because the frame
    runs another function;
  - `test/saved_functions_test.la`: a frame above `APPLY` may run another function now; the
    register `APPLY` called from must still hold a function value, which the test checks.
- **The `APPLY` check drops its arity comparison** with the rest of "which function": a tail call
  may have replaced the function the value named.
- **`load.la` ends at 498 lines.**
- **Decision 59**; the open question on tail calls is closed, and with it the instruction set
  question has nothing left open.
