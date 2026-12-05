## FEATURE: A register can hold a function, with some of its arguments bound, and APPLY calls it

## OBJECTIVE
A closure is a function with its first arguments fixed:

```
; make_adder returns a function that adds n; main applies it.
.function main 0 3
    LOADK   r0, 10
    CALL    r0, make_adder      ; r0 = add with 10 bound
    LOADK   r1, 5
    APPLY   r0, 1               ; add(10, 5)
    PRINT   r0                  ; 15
    RETNIL

.function make_adder 1 2        ; n in r0
    FUNC    r1, add             ; r1 = <function>
    BIND    r1, r0, 1           ; r1 = add with r0 bound as its first argument
    RET     r1

.function add 2 3
    ADD     r2, r0, r1
    RET     r2
```

```
lughac run examples/run.la -- examples/adder.dasm
15
```

`examples/map.dasm` passes a function to a `map` written in diesel, which applies it to each
element of an array.

## CONTEXT
- **Read first:**
  - the open question "The instruction set, still to settle";
  - decisions 49 and 50 (continuations as values, and saving them);
  - `src/value.la`, `src/instr.la`, `src/load.la`, `src/vm.la`, `src/effects.la`,
    `src/bytes.la`, `src/restore_check.la`, `src/asm_reader.la`, `src/disassembler.la`.
- **New:**
  - `src/functions.la`: what `FUNC`, `BIND` and `APPLY` do, as `numbers` and `compound` do for
    theirs;
  - `src/host_calls.la`: the VM's host-call state (its bindings, the waiting call, the number of
    calls made and the inline calls answered) grouped as `HostCalls`, with `call_host` and
    `call_for` as its methods, as `effects.la` groups frames and stack as `Run`. `vm.la` (500
    lines) holds one and delegates to it. Fields stay module-private. `vm.la` should end near
    460;
  - `examples/adder.dasm`, `examples/map.dasm`, `test/functions_test.la`.
- **Changed:**
  - `value`: `Value.Fn(Closure)`;
  - `instr`, the assembler and disassembler: `FUNC` (36), `BIND` (37), `APPLY` (38);
  - `load`: checks their registers and function;
  - `stops`: faults `NotAFunction` and `Arity`; `ToHost` covers functions;
  - `bytes`, `snapshot` (version 11), `restore_check`: function values saved and checked;
  - `docs/DASM_GUIDE.md`.
- **Principles:**
  - **Values never change:** a closure holds copies, by the user's choice; shared state is a
    handler's job.
  - **Trust no byte:** a restored function value names a function that exists, with no more
    arguments bound than it takes.
- **Decisions:** settles "functions as values" and "closures" in the open question "The
  instruction set, still to settle", as a new decision; tail calls stay open there.

## REQUIREMENTS

### Must Do
- **`FUNC rA, name`:** `rA` = function `name` as a value, nothing bound.
- **`BIND rA, rB, n`:** `rA` = the function value in `rA` with the `n` values in `rB` onwards
  added to the end of its bound arguments. `n` may be 0.
- **`APPLY rA, n`:** calls the function value in `rA` with its bound arguments followed by the
  `n` values in `rA+1` onwards, in a frame of its own as `CALL` does; the result lands in `rA`.
- **Faults:**
  - `NotAFunction(instruction, r, value)`: `BIND` or `APPLY` on a register that holds no
    function: "APPLY needs a function, but r0 holds int 3";
  - `Arity(function, takes, given)`: `BIND` binding more arguments than the function takes, or
    `APPLY` giving it a different number in all: "add takes 2 arguments, but was given 3";
  - `CallStackOverflow` as for `CALL`;
  - `ToHost` for a function value in a host call's arguments, as for a continuation; an answer
    holding one is a `BadAnswer`.
- **Load checks:** `FUNC` names a function that exists; `BIND`'s `rB` to `rB+n-1` and `APPLY`'s
  `rA` to `rA+n` lie in the frame's window.
- **The value:**
  - prints as `<function>`, and its kind is `function`;
  - two are equal when they hold the same function and equal bound arguments;
  - nests like an array: its bound values count toward the depth limit, and it holds at most
    255 of them, the most registers a frame has;
  - can be an argument, a result, an array element, a field, a bound argument, and passed to a
    script's handler or through a continuation.
- **Saved runs:** a function value is saved (tag 9: the function, then its bound values) and
  restored. Restoring checks the function exists and has no more arguments bound than it takes,
  and checks its bound values as any value. Snapshot version 11. The call log refuses tag 9, as
  it does continuations.

### Must NOT Do
- **No shared mutable cells** (user's choice) and no new kind of `.function` declaration.
- **No function values to or from the host,** and no calling a script's function from the host:
  a later PRP.
- **No tail calls** yet.

## DESIGN
- **`Closure { function: u16, bound: Value[] }`,** fields package-visible, so a host can't build
  one; `broken` refuses one anyway.
- **Encoding:** `FUNC` is ABx (`a`, function in `bx`); `BIND` is ABC (`a`, `b`, `c` = `n`);
  `APPLY` is ABC (`a`, `b` = `n`, `c` = 0).
- **`functions.step(l, i, mut stack, base)`** does `FUNC` and `BIND`;
  **`functions.apply(l, mut run, limit, a, n)`** checks the value and the count and calls
  `effects.enter`.
- **`value`:** `holds_continuation` becomes `script_only`, true for a continuation or a function
  value at any depth; `depth` counts a function value as a container.

## TESTS
- [x] `test/functions_test.la`:
  - `FUNC` then `APPLY` with all arguments; with none (a function taking 0);
  - `BIND` then `APPLY`; `BIND` twice; `BIND 0`;
  - the objective (a closure returned from a function);
  - a function value in an array, a record, and passed as an argument (`map`);
  - recursion through a function value;
  - each fault: `NotAFunction` for `BIND` and `APPLY`, `Arity` for each, `CallStackOverflow`,
    `ToHost`, an answer holding a function;
  - printing, `STR`, `EQ`, `LEN` refusing one;
  - a function value through a handler and a resumed continuation.
- [x] `test/assembler_test.la` (or a new file if it passes 500 lines), `test/load_test.la`:
  assembling, disassembling, and the load checks.
- [x] `test/saved_continuations_test.la` or a new `test/saved_functions_test.la`: saved and
  restored; a bad function number or too many bound arguments refused; the call log refuses
  tag 9; no change to one byte panics.

## ACCEPTANCE
- [x] The objective's command gives the output shown; `examples/map.dasm` runs.
- [x] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [x] Every `public` item documented; CHANGELOG, `docs/DASM_GUIDE.md`, TODO and DECISIONS updated.

## CALLS MADE IN DISCOVERY (for review)
- **Copied values, not shared cells,** by the user's choice.
- **Closures as bound arguments (`BIND`),** not a list of captures declared on the function: a
  compiler lifts a closure's free variables into its first parameters, so `.function` stays as
  it is, and `BIND` doubles as partial application.
- **`APPLY rA, n` with the count in the instruction,** so `load` can check the registers it reads,
  and the result in `rA`, as `CALL`, `HANDLE` and `RESUME` do.
- **Names:** `FUNC`, `BIND`, `APPLY`; prints as `<function>`, as a continuation prints as
  `<continuation>`, so output doesn't depend on function numbering.
- **Equality is structural,** as for every other value.
- **No function values across the host boundary yet,** as for continuations: the host has no way
  to call one until "calls from the host into the script".
- **The split of `vm.la`:** its host-call state grouped as `HostCalls` in `host_calls.la`, by the
  user's choice after the first plan (`vm_host.la`) turned out to need an import cycle.

## CHANGES MADE WHILE BUILDING (for review)
- **The split of `vm.la`** is `host_calls.la` (`HostCalls`), by the user's choice, after the
  approved `vm_host.la` turned out to need an import cycle. `HostCalls.call` gives the answer back
  instead of writing the register, so the run loop's `Step` stays in `vm.la`. `vm.la` ends at 454
  lines.
- **A function value may bind up to 65,535 arguments,** the most parameters a function has, not
  255: a function may take more parameters than a frame has registers to name, and a run that
  bound them must save and restore.
- **`Loaded` keeps the functions' names** (`name_of`), so `Arity` can say "add takes 2 arguments";
  a function without a name is "function N". Running never reads them.
- **`BIND` refuses values nested over 32 deep** with `TooBig`, as `APPEND` and `SETF` do.
- **A program's entry function may return a function value** to its host as its result, as it may
  a continuation: it is a result, not a call. The test that an answer can't hold one uses this.
- **`asm_operands.small`** reads `BIND`'s and `APPLY`'s counts.
- **Tests:** `test/functions_test.la`, `test/function_programs_test.la` (encoding, assembly, load
  checks) and `test/saved_functions_test.la`. Three old tests moved with the change: the `ToHost`
  sentence, the first unknown opcode (now 39) and the first unknown value tag (now 10).
- **Decision 55** settles function values and closures; tail calls stay open.
