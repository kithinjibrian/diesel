## FEATURE: The VM runs a program's entry function

## OBJECTIVE
A loaded program runs, instruction by instruction, until its entry function returns:

```lugha
// Prints 1 to 3, then returns 3.
//   0: LOADK  r0, k0        r0 = 1 (the counter)
//   1: LOADK  r1, k1        r1 = 3 (the limit)
//   2: LOADK  r2, k0        r2 = 1 (the step)
//   3: LE     r3, r0, r1    r3 = counter <= limit
//   4: JMPF   r3, +3        leave the loop when it isn't
//   5: PRINT  r0
//   6: ADD    r0, r0, r2
//   7: JMP    -5            back to 3
//   8: RET    r1
let mut vm = Vm.new(loaded);
vm.run()          // Ok(Value.Int(3))
vm.output()       // ["1", "2", "3"]
```

and stops with an error saying what went wrong and where when an instruction can't do its work:
`function 0, instruction 6: ADD overflowed`.

## CONTEXT
- Read first: DECISIONS.md decisions 1, 5 to 9 and 12; DESIGN.md's machine; `src/load.la`, whose
  `Loaded` this runs.
- Creates `src/vm.la` and `test/vm_test.la`. Adds to `src/value.la`. Changes `src/lib.la`'s
  module list.
- Depends on no open decision.
- Lugha you'll need, beyond earlier PRPs: methods taking `mut self` (`lughac skill
  concepts/03-structs-and-enums`), `loop` and `break` (`concepts/04-match-and-patterns` and
  `concepts/09-iterators`), `checked_add` and its kin (`library/numbers-time-random`).

## REQUIREMENTS

### Must Do
- **`src/value.la`** gains two methods:
  - `is_false(self): bool`: `true` for `false` and `nil`, and `false` for everything else, `0`
    included (decision 8).
  - `kind(self): string`: `"int"`, `"bool"` or `"nil"`, for error messages.
- **`src/vm.la`:**
  - `public struct Vm` holding the loaded program, the stack of values, the frames and the output.
  - `public fun Vm.new(l: Loaded): Vm`: a VM ready to run the entry function, with one frame
    whose registers are all `nil`.
  - `public fun run(mut self): Result<Value, RunError>`: runs until the entry function returns,
    and gives back what it returned.
  - `public fun output(self): string[]`: every line `PRINT` wrote, in order, including those
    written before an error.
  - `public struct RunError` and `public enum Fault` with `Display`, as in DESIGN.
- **Every instruction but `CALL`**, doing what decisions 3, 5, 6, 8, 9 and 12 say:

| Instruction | Does |
| --- | --- |
| `MOVE` | `rA = rB` |
| `LOADK` | `rA = constant Bx` |
| `LOADNIL`, `LOADBOOL` | `rA = nil`, `rA = true` or `false` |
| `ADD`, `SUB`, `MUL` | ints only; overflow is a fault |
| `DIV` | ints only; rounds toward zero; dividing by zero is a fault, and so is the smallest int divided by −1 (overflow) |
| `MOD` | ints only; the sign of `rB`; by zero is a fault; the smallest int `MOD` −1 is `0` |
| `NEG` | ints only; negating the smallest int is overflow |
| `EQ` | any two values; different kinds are not equal |
| `LT`, `LE` | ints only |
| `NOT` | `rA = rB.is_false()` |
| `JMP` | `ip += distance` |
| `JMPF` | `ip += distance` when `rA.is_false()` |
| `PRINT` | adds `"{rA}"` to the output |
| `RET`, `RETNIL` | in the entry function, the program ends with `rA`, or `nil` |
| `CALL` | a fault for now: `CallsNotRun` |

### Must NOT Do
- No calls: `CALL` gives the `CallsNotRun` fault. Frames, windows and returning to a caller are
  PRP-004, which also removes that fault.
- No checks `load` already made: registers, constants and jump landings are trusted. A `Loaded`
  can't hold a bad one.
- No limit on how long a program runs: a program that loops for ever runs for ever.

## DESIGN

**The machine** follows DESIGN.md, so calls can be added without reshaping it:

```lugha
public struct Vm {
    private program: Loaded,
    private stack: Value[],       // every frame's registers, one window each
    private frames: Frame[],      // the entry's frame only, for now
    private output: string[],
}

struct Frame {
    function: u16,   // which function is running
    ip: i64,         // the next instruction to run
    base: i64,       // where its window starts in the stack
}
```

Register `rN` of the running frame is `stack[base + N]`. With one frame, `base` is 0, but writing
every register access through `base` now is what lets PRP-004 add frames without touching the
instructions.

**The loop** is fetch, move on, then do:

```
loop {
    let i = code[ip];
    ip = ip + 1;
    match i { … }
}
```

`ip` moves on before the instruction runs, which is why a jump adds its distance to the position
after itself (decision 5).

**Faults: `RunError`**, the same shape as `LoadError`:

```lugha
public struct RunError {
    function: i64,     // the function running
    at: i64,           // the instruction that faulted
    fault: Fault,
}
```

| `Fault` | When |
| --- | --- |
| `Overflow(string)` | an `ADD`, `SUB`, `MUL`, `DIV` or `NEG` result doesn't fit; holds the instruction's name |
| `DivisionByZero(string)` | `DIV` or `MOD` by zero; holds the name |
| `NotAnInt(string, u8, Value)` | arithmetic, `LT` or `LE` given a non-int; holds the name, the register and its value |
| `CallsNotRun` | a `CALL` runs |

`Display` reads like `function 0, instruction 6: ADD overflowed` or `function 0, instruction 2: LT
needs ints, but r1 holds true`.

**A trap in Lugha's arithmetic:** `i64.MIN % -1` panics with an integer overflow, though the true
answer is `0`, and there is no `checked_rem`. Decision 7 doesn't count `MOD` as able to overflow,
so `MOD` by −1 must give `0` without computing `%`. `checked_div` returns `None` both for zero and
for `i64.MIN / -1`, so check for zero first to tell the faults apart.

## TESTS
All in `test/vm_test.la`, with helpers to build, load and run a one-function program.

- [ ] The counting loop from OBJECTIVE prints `1`, `2`, `3` and returns `3`.
- [ ] `RETNIL` returns `nil`; a program that only returns gives no output.
- [ ] Every register of the entry function starts as `nil`.
- [ ] One test per instruction, each checking the register it writes.
- [ ] `DIV` and `MOD` with negative numbers: `-7 / 2` is `-3`, `-7 % 2` is `-1`, `7 % -2` is `1`.
- [ ] `EQ` of different kinds is `false`; of equal ints, bools, and two `nil`s, `true`.
- [ ] `NOT` and `JMPF`: `false` and `nil` count as false, `0` and `true` don't.
- [ ] Each fault, checking the whole `RunError`: overflow in `ADD`, `SUB`, `MUL`, `NEG` and `DIV`;
  division by zero in `DIV` and `MOD`; a non-int in arithmetic and in `LT`; `CALL`.
- [ ] `i64.MIN MOD -1` is `0`, not a fault.
- [ ] Output written before a fault is kept.
- [ ] `RunError`'s text, for one fault of each kind.

## ACCEPTANCE
- [ ] Every test above passes with `lughac test`, and the earlier 63 still do.
- [ ] `lughac fmt --check` is clean, with no warnings.
- [ ] Every `public` item has a `/** … */` doc comment; `src/vm.la` starts with a module comment.
- [ ] Every file is at most 500 lines.
- [ ] Nothing a program does can make the VM panic: every failure is a `RunError`.

## CALLS MADE FOR REVIEW
- **`CALL` is a fault until PRP-004,** rather than a panic or leaving it out of the `match`:
  `load` accepts programs with calls, and the VM must never panic on a program `load` accepted.
- **`Vm` keeps a frames list now** with one frame, and reaches registers through `base`, so the
  next PRP adds calls without rewriting the instructions.
- **`run` returns the entry's result; output is read separately** with `output()`, so the lines
  printed before a fault are still there to see.
- **Faults hold the instruction's name** (`"ADD"`) rather than the whole `Instr`, which is all
  the message needs.
- **`NotAnInt` holds the register and its value,** so the message says which operand was wrong
  and what it held.
- **`is_false` and `kind` live on `Value`,** since they're about values, not about running.
- **No step limit:** an endless loop runs for ever. A limit, like the frame limit, can be added
  when something needs to stop a program from outside.
