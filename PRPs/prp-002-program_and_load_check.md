## FEATURE: Programs are built from sections and checked once before they run

## OBJECTIVE
A program can be written down as its sections, and `load` either accepts it, giving back a form the
run loop can trust, or refuses it saying what is wrong and where:

```lugha
import diesel.value { Value };
import diesel.program { Program, Function };
import diesel.instr { Instr };
import diesel.load;

let square = Function { params: 1, registers: 2, code: words([
    Instr.Mul(1, 0, 0),
    Instr.Ret(1),
]) };
let main = Function { params: 0, registers: 1, code: words([
    Instr.LoadK(0, 0),
    Instr.Call(0, 1),
    Instr.Print(0),
    Instr.RetNil,
]) };
let p = Program { constants: [Value.Int(5)], functions: [main, square], entry: 0 };

load.load(p)                                   // Ok(…)
load.load(Program { entry: 7, ..p })           // Err: the entry names no function
```

(`words` is a test helper that encodes a list of instructions.) Nothing runs yet: that is PRP-003.

## CONTEXT
- Read first: DECISIONS.md decisions 1, 3, 4, 5, 8, 10, 11 and 12; DESIGN.md's machine;
  `docs/CODE_STYLE.md`; `src/instr.la`, which this builds on.
- Creates `src/value.la`, `src/program.la`, `src/load.la`, `test/load_test.la`.
- Depends on no open decision.
- Lugha you'll need, beyond PRP-001's: structs, methods and `impl` (`lughac skill
  concepts/03-structs-and-enums`), private fields and visibility (`concepts/13-modules-and-packages`),
  arrays and `for` loops (`concepts/06-collections`, `concepts/09-iterators`).

## REQUIREMENTS

### Must Do
- **`src/value.la`:** `public enum Value { Int(i64), Bool(bool), Nil } with Eq`, with `Display`
  giving the text `PRINT` will write: an int in decimal, `true` or `false`, `nil`.
- **`src/program.la`:** the sections, as plain public structs anyone can build:
  - `public struct Function { params: u16, registers: u16, code: u32[] }`
  - `public struct Program { constants: Value[], functions: Function[], entry: u16 }`
- **`src/load.la`:**
  - `public fun load(p: Program): Result<Loaded, LoadError>`: checks the whole program; on success,
    gives back a `Loaded` whose code is already decoded into `Instr`s.
  - `public struct Loaded` with **private** fields, so only `load` can build one, and
    package-visible methods (no `public`) for the run loop to read it: its constants, its functions'
    parameter and register counts and decoded code, and its entry.
  - `public struct LoadError` and `public enum Problem` with `Display`, as in DESIGN.
- **Every check of decisions 10, 11 and 12**, listed under DESIGN, each giving its own `Problem`.
- The first problem found is the one returned; checks run function by function, instruction by
  instruction, in order.

### Must NOT Do
- No running: no frames, no stack, no arithmetic on values, no truth rule. That is PRP-003.
- No checks that need values while running: an operand's kind, overflow, division by zero, the
  frame limit. Those happen in the run loop (decision 7).
- No change to `instr`.

## DESIGN

**Why `load` gives back a `Loaded`, not just `Ok(())`.** The run loop needs to trust that every
register, constant, jump and call it meets is valid, so it never checks them again (decision 10).
If `load` only answered yes or no, nothing would stop someone running a program that was never
checked. A `Loaded` can only be built by `load` (its fields are private), and the run loop will only
accept a `Loaded`: so a program that runs is a program that was checked, and the type system says
so. This is sometimes called "parse, don't validate". The decoded `Instr`s inside it also spare the
run loop from decoding a word on every step.

**Where things go wrong: `LoadError`.**

```lugha
public struct LoadError {
    function: u16,         // which function; the entry check uses the entry's number
    at: Option<i64>,       // which instruction, when the problem is in one
    problem: Problem,
}
```

`Display` reads like `function 1, instruction 3: register r7 is outside the function's 4
registers`, or without `instruction …` when `at` is `None`.

**The checks, and their `Problem`:**

| Check | `Problem` |
| --- | --- |
| The entry names a function | `NoEntry` |
| The entry takes no parameters | `EntryTakesParams(u16)` |
| A function declares at most 256 registers | `TooManyRegisters(u16)` |
| A function takes no more parameters than it has registers | `TooManyParams(u16)` |
| Every word decodes | `BadWord(DecodeError)` |
| Every register an instruction names is below the function's count | `RegisterOutside(u8)` |
| Every `LOADK` names a constant that exists | `NoConstant(u16)` |
| Every jump lands inside the function: `at + 1 + distance` is in `0 .. code.len` | `JumpOutside(i64)`, holding the landing position |
| Every `CALL` names a function that exists | `NoFunction(u16)` |
| A `CALL`'s argument registers, `A` to `A + n - 1`, are inside the caller's window | `ArgumentsOutside(u8, u16)`, holding `A` and `n` |
| The last instruction is `JMP`, `RET` or `RETNIL`; an empty function has none | `FallsOffEnd` |

**Which registers an instruction names:** every register operand it has, read or written. A
private helper returning them as a list (`fun registers(i: Instr): u8[]`) keeps the register check
to one loop for all 20 instructions.

## TESTS
All in `test/load_test.la`, with a `words(is: Instr[]): u32[]` helper at the top.

- [ ] The `square` program from OBJECTIVE loads.
- [ ] A loaded program gives back what went in: its constants, entry, and each function's counts
  and decoded code.
- [ ] `Value`'s text: `5`, `-3`, `true`, `false`, `nil`.
- [ ] One test per `Problem`, each building the smallest program that has it and checking the
  whole `LoadError`: function, position and problem.
- [ ] Jumps: landing on the first and on the last instruction loads; one before the first and one
  past the last are refused.
- [ ] `CALL` with exactly enough argument registers loads; one fewer is refused. A call to a
  function with no parameters needs only `A` inside the window.
- [ ] A function with 256 registers loads, and one with 257 is refused.
- [ ] When a program has two problems, the first in order is the one reported.
- [ ] `LoadError`'s text, with and without an instruction position.

## ACCEPTANCE
- [ ] Every test above passes with `lughac test`, and PRP-001's still do.
- [ ] `lughac fmt --check` is clean, with no warnings.
- [ ] Every `public` item has a `/** … */` doc comment; each new file starts with a module comment.
- [ ] Every file is at most 500 lines.
- [ ] Only `load` can build a `Loaded`: a test or another module writing `Loaded { … }` doesn't
  compile.

## CALLS MADE FOR REVIEW
- **`load` returns a `Loaded`** that only it can build, holding decoded instructions, rather than
  checking and returning nothing: reasons in DESIGN.
- **Counts are `u16`:** 256 registers doesn't fit a `u8`, and parameters can be as many as
  registers. Function numbers are `u16` because `CALL`'s `Bx` is.
- **One `LoadError` struct** saying where, with a `Problem` enum saying what, rather than one enum
  repeating the function and position in every variant.
- **The first problem only**, not every problem: a program is either loadable or not, and the
  first problem is enough to fix. Reporting all of them can come later if the assembler wants it.
- **Constants may be any `Value`**, `nil` and booleans included: decision 3 gives those their own
  instructions but doesn't forbid them in the pool, and refusing them would be a rule with no
  reason.
- **Functions have no names yet.** Errors say `function 1`; a names section comes with the
  disassembler.
- **Three modules** (`value`, `program`, `load`), since the run loop will import values and
  programs without needing the checker.
