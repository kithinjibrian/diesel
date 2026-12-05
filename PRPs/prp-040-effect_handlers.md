## FEATURE: A script handles operations itself: a handler catches an operation, holds the paused rest of the computation as a value, and may resume it once, later, never or many times

## OBJECTIVE
```
.effect ask 1
.host fetch 1

.handler fixed greet
.on ask fixed_ask

.function main 0 1
    HANDLE  r0, fixed           ; call greet with the handler around it
    PRINT   r0                  ; hi Ann
    RETNIL

.function greet 0 2
    LOADK   r0, "name?"
    PERFORM r0, ask             ; greet pauses; fixed_ask runs
    LOADK   r1, "hi "
    CONCAT  r0, r1, r0
    RET     r0

.function fixed_ask 2 3         ; ask's argument, then the paused rest of greet
    LOADK   r2, "Ann"
    RESUME  r1                  ; greet carries on with "Ann"; r1 = what greet returned
    RET     r1                  ; HANDLE's result
```

It prints `hi Ann`. Three more programs, in the tests, prove the rest:
- **An exception:** a clause that never resumes ends `HANDLE` with its own value.
- **Resuming twice:** a `choose` clause resumes the same continuation with each of `[1, 2, 3]` and
  collects every result.
- **A mock:** a handler on the `.host` operation `fetch` answers it from the script, and the host is
  never called.

## CONTEXT
- **Read first:**
  - DESIGN.md;
  - decisions 45 to 47;
  - `src/vm.la`, `src/stops.la`, `src/value.la`, `src/program.la`, `src/load.la`, `src/snapshot.la`,
    `src/bind.la`, `src/asm_reader.la`.
- **New:**
  - `src/effects.la`: capturing frames into a continuation and putting them back, as functions over
    frames and registers. This keeps `vm.la` under 500 lines; it is the split this PRP proposes.
  - `src/asm_handlers.la`: reading `.handler` and `.on` lines, if `asm_reader.la` would pass 500
    lines;
  - `test/handlers_test.la`, `test/asm_handlers_test.la`.
- **Changed:**
  - `program`: the hosts section becomes an **operations** section, `Op { name, params, host }`,
    and a new **handlers** section, `Handler { body, clauses: Clause[] }` with
    `Clause { op, function }`;
  - `instr`: `CALLH` becomes `PERFORM` (slot 21); `HANDLE` takes slot 34, `RESUME` slot 35;
  - `value`: a new kind, `Cont(Continuation)`;
  - `stops`: `Frame` gains `handler`; `Call.host` becomes `Call.op`; new faults;
  - `vm`, `load`, `bind`, `timers`, `snapshot`, `fingerprint`, `bytes`, `text`, `json_values`,
    `host`, `replay`, the assembler and disassembler, examples, the tests that use host calls, and
    `docs/DASM_GUIDE.md`.
- **Principles:**
  - **Prefer the more expressive primitive.** diesel is where Lugha's restraint doesn't apply.
  - **The VM holds mechanisms, the host holds policies.** The host is the outermost handler.
  - **Errors in a running program are values,** and a bad program is a VM error, never a panic.
- **Decisions:** records two new ones:
  - "diesel is Lugha's laboratory for ideas Lugha doesn't allow", superseding 47's purpose;
  - "A script handles operations with deep, multi-shot effect handlers; the host is the outermost
    handler", amending 45.

  Concurrency stays open, narrowed. None it depends on is open.

## REQUIREMENTS

### Must Do
- **Declaring operations:**
  - `.effect NAME N` declares an operation the script handles;
  - `.host NAME N` declares one the host handles unless a script handler takes it first;
  - both share one namespace and one section, in the order written.
- **Declaring handlers:**
  - `.handler NAME BODY` declares a handler that runs function `BODY`;
  - each following `.on OP FUNCTION` line adds a clause: `OP` performed under it runs `FUNCTION`.
- **`HANDLE rA, h`** (ABx) calls handler `h`'s body with its arguments from `rA` onwards, as
  `CALL` does, its frame marked with `h`. The body's result lands in `rA`.
- **`PERFORM rA, op`** (ABx), with the operation's arguments from `rA` onwards:
  - **A frame's handler has a clause for `op`** (the nearest such frame, searched from the top):
    that frame and every frame above it are taken off and become a continuation. The clause
    function is then called from the frame below, with the operation's arguments and the
    continuation, and its result lands in the register `HANDLE` named.
  - **No script handler takes it, and `op` is `.host`:** the host's binding, inline or yielding,
    exactly as `CALLH` was, logged.
  - **No script handler takes it, and `op` is `.effect`:** the fault `Unhandled(name)`.
- **`RESUME rA`** resumes the continuation in `rA` with the value in `rA+1`:
  - its frames go back on top of the running frame, the bottom one still marked with its handler,
    so later operations go to the same handler (deep handlers);
  - the paused `PERFORM`'s register gets the value;
  - when the handled body returns, its result lands in `rA`.

  The continuation in `rA` is unchanged, so `RESUME` on another copy of it runs it again
  (multi-shot).
- **A clause that returns without resuming** gives `HANDLE`'s result: an exception.
- **A continuation is a value:**
  - it can be stored, passed and compared like any other;
  - it prints as `<continuation>`, and its kind is `continuation`;
  - it may not reach the host: a continuation in a host call's arguments is the fault
    `ToHost(name)`, and an answer holding one is a bad answer.
- **Checked when loading:**
  - an operation declared twice;
  - a `.handler` naming no function, or an `.on` naming an unknown operation or function;
  - one operation in two clauses of one handler;
  - a clause function that doesn't take the operation's parameters plus one;
  - `HANDLE` naming no handler, or with arguments past the window;
  - `PERFORM` naming no operation;
  - `RESUME` with `rA+1` past the window.
- **Binding:**
  - the host binds every `.host` operation and no other;
  - binding an `.effect` is `BindError.NotHost(name)`;
  - a timer on an `.effect` is `TimerError.NotHost(name)`.
- **Faults:**
  - `Unhandled(name)`;
  - `NotAContinuation(instruction, register, value)`;
  - `ToHost(name)`;
  - `CallStackOverflow` when resuming would pass the frame limit.
- **Snapshots:**
  - version 9 saves each frame's handler;
  - restoring checks that a marked frame was called by a `HANDLE` of that handler, in the frame
    below, or that an unmarked frame was called by a `CALL`;
  - a run holding a continuation anywhere in its registers can't be saved yet:
    `Fault.Unsaveable("it holds a continuation")`;
  - the host library refuses a step it can't save (`Refusal.Unsaveable`) and never panics.

### Must NOT Do
- **No closures, and no return clauses:** a clause is a named function, and a handled body's
  result passes through as it is.
- **No saving continuations:** the next PRP.
- **No shallow handlers,** and no handler installed except by `HANDLE`.
- **No change to the call log's format or to replay.** Handlers are deterministic; host calls
  inside handled code are logged as before.

## DESIGN
- **`Continuation`** lives in `value.la`, beside `Value`, so `Value` can hold it:
  `{ frames: ContFrame[], registers: Value[], at: u8 }`, where:
  - each frame's base is relative to the captured part, and its `result` is relative too;
  - `at` is the register the paused `PERFORM` waits on, in the top frame.

  `Frame` in `stops` gains `handler: i64`, -1 when none.
- **Capturing at handled frame `i`:**
  - frames `i..` and the registers from frame `i`'s base are cut off into the continuation;
  - frame `i`'s `result` register, in frame `i-1`, is kept so the clause's result lands there;
  - the clause runs as a call from frame `i-1`.
- **Resuming:**
  - the continuation's frames are pushed with their bases moved past the resumer's registers;
  - the bottom one's `result` becomes the `RESUME`'s `rA`;
  - its `at` register gets the value.
- **Opcodes:** `PERFORM` 21 (ABx), `HANDLE` 34 (ABx), `RESUME` 35 (A).
- **Assembly:**
  - `.on` before any `.handler`, a malformed line, or an unknown name each have their own
    `AsmProblem`;
  - the disassembler prints operations, then handlers with their `.on` lines, before functions.
- **Renames, breaking on purpose:**
  - `Host` becomes `Op`, `hosts()` becomes `ops()`, `Call.host` becomes `Call.op`;
  - `NoHost` becomes `NoOp`, `HostNamedTwice` becomes `OpNamedTwice`, and so on.

## TESTS
- [x] `test/handlers_test.la`:
  - the objective;
  - a clause that never resumes;
  - a continuation resumed twice;
  - handled code that calls functions before it performs, so several frames are captured;
  - a handler on a `.host` operation (the host isn't called), and one that lets it through;
  - nested handlers: the nearest takes it; a clause performing goes to the outer one;
  - `Unhandled`;
  - `NotAContinuation`;
  - `ToHost`;
  - a resumed computation that performs again reaches the same handler;
  - a yielding host call from inside handled code, resumed by the host;
  - the frame limit on `RESUME`.
- [x] `test/asm_handlers_test.la`:
  - `.effect`, `.host`, `.handler` and `.on` read and print back;
  - each assembly error, with its line and column.
- [x] `test/load_test.la`: each new load error.
- [x] `test/snapshot_test.la`:
  - a run waiting inside a handled body saves and restores;
  - a marked frame without its `HANDLE` is refused;
  - a run holding a continuation can't be saved.
- [x] `test/host_calls_test.la` and the other tests: updated for `PERFORM`, `Op` and `Call.op`.

## ACCEPTANCE
- [x] The objective prints `hi Ann`; the resume-twice program prints every result.
- [x] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [x] Every `public` item documented.
- [x] CHANGELOG, `docs/DASM_GUIDE.md`, DESIGN.md (the new principle) and CLAUDE.md updated.

## CALLS MADE IN DISCOVERY (for review)
- **Effect handlers, chosen by the user,** after discussing what diesel is for: a playground for
  ideas Lugha doesn't allow.
- **Deep handlers,** as in OCaml and Koka: a resumed computation stays under its handler.
- **Multi-shot from the start:** values are immutable, so resuming a continuation twice costs a
  copy, not a design.
- **Clauses are named functions, given the operation's arguments and the continuation:** no
  closures needed yet.
- **Script handlers may catch `.host` operations:** mocks and tests for free. The host is the
  outermost handler.
- **`CALLH` becomes `PERFORM`, and hosts become operations:** once a handler can intercept, a
  call doesn't only go to the host.
- **`.effect` and `.host` stay separate declarations,** so the host binding is still checked
  before the program runs, and an unhandled script operation is a clear fault.
- **Continuations can't reach the host,** since its call log can't hold one. They can't be saved
  until the next PRP, which must check every frame inside one on restore.

## CHANGES MADE WHILE BUILDING (for review)
- **`effects.la` also starts calls,** and the frames and stack are one struct, `Run`, that the VM
  lends it whole. Lugha won't lend two fields of one value mutably at once, and lending them
  separately would have pushed `vm.la` past 500 lines (it is 484).
- **Restoring accepts every way the VM starts a frame,** not only `CALL` and `HANDLE`: a handled
  frame put back by `RESUME`, and a clause's frame sitting on the `HANDLE` or `RESUME` whose body
  performed. A waiting run must also wait on a `.host` operation that no handler in its frames
  takes.
- **`asm_handlers.la` reads the `.effect` and `.host` lines too,** with the handlers, and
  `Callee` moved to `asm_operands`, so the reader stays under 500 lines with no import cycle.
- **A program keeps no handler names,** so the disassembler names each `hN`, which the assembler
  reads back.
- **Load errors:** `NoBody`, `ClauseNoOp`, `ClauseNoFunction`, `OpInTwoClauses`, `ClauseParams`,
  `NoHandler`, `TooManyHandlers`, and `ConstantIsContinuation` for a continuation a host put among
  a program's constants. `RESUME` past the window is `ArgumentsOutside(a, 2)`.
- **A continuation the entry returns reaches the host** as `Stop.Done`'s value. It can't be
  resumed there, passed back (it is a bad answer) or read back from bytes; JSON shows it as
  `"<continuation>"`, and a fingerprint writes it as tag 8, never read.
- **`Refusal.Unsaveable(why)`** in the host library, and two examples, `examples/greet.dasm` (the
  objective) and `examples/choose.dasm` (resuming three times).
