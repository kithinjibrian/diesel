## FEATURE: Assembly text declares effects and asks for them

## OBJECTIVE
A program with effects can be written, printed and run as text:

```
; Asks a manager to approve a refund of 500, and prints the answer.

.effect approve 1

.function main 0 1
    LOADK   r0, 500
    EFFECT  r0, approve
    PRINT   r0
    RETNIL
```

- `assembler.assemble` builds the effects section from the `.effect` lines, and `EFFECT r0,
  approve` asks for effect 0.
- `disassembler.disassemble` prints the same text back, and it assembles to the same program.
- `lughac run examples/run.la -- examples/approve.dasm` prints, and exits 1:
  `examples/approve.dasm: the program asked for effect "approve", and this runner performs none`.

## CONTEXT
- Read first: PRP-008 and decision 17 (effects and yielding); decision 13 (names and labels in
  text); `src/asm_reader.la`, `src/assembler.la`, `src/disassembler.la`, `src/asm_error.la`.
- `src/asm_reader.la` is at 467 lines. This PRP first moves the readers of single operands into a
  new module, `src/asm_operands.la`, with no change in behaviour, then adds effects.
- Changes `src/asm_reader.la`, `src/assembler.la`, `src/disassembler.la`, `src/asm_error.la`,
  `src/lib.la` (the module list); adds `src/asm_operands.la` and `examples/approve.dasm`.
- Depends on decision 17, resolved. No open decision.

## REQUIREMENTS

### Must Do
- **The split, first and on its own:** `reg`, `boolean`, `constant`, `target`, `callee`,
  `check_name`, `name_at`, `expect_end`, `count` and `fail` move to `asm_operands.la`. Every test
  passes unchanged before anything else is added.
- **`.effect NAME PARAMS`** declares an effect. Effects are numbered in the order their lines
  appear, from 0. The line may come anywhere: before, between or inside functions, since it
  belongs to the program, not to a function. `NAME` follows the same rule as a function's name.
- **`EFFECT rA, NAME`** asks for the effect called `NAME`, which may be declared on a later line,
  as a function may be called before its `.function` line.
- **New errors:**
  - `BadEffectLine`: a `.effect` line without a name and a parameter count. Reads
    `a .effect line needs a name and a parameter count`.
  - `DuplicateEffect(string)`: two effects with one name. Reads
    `there is already an effect called {name}`.
  - `UnknownEffect(string)`: an `EFFECT` naming no declared effect. Reads
    `no effect called {name}`.
  - `UnknownDirective`'s message names `.effect` among the directives.
- **The disassembler** prints each effect as a `.effect` line, in order, after the `.entry` line if
  there is one and before the first function, separated by a blank line; and `EFFECT rA, NAME`.
  A program with effects round-trips: its text assembles back to exactly the same program.
- **An example,** `examples/approve.dasm`: the objective's program, with a comment that the runner
  performs no effects.
- **The runner's refusal is tested** through text: `run_text` of a program that asks for an effect
  gives `Failure.Unanswered("approve")`, keeping the lines it printed first.

### Must NOT Do
- **No `eN` form.** Every effect has a name (decision 17), so text always uses it. `eN` was only a
  stopgap in the disassembler.
- **No answers in the runner.** A runner that answers effects (from a file, or by asking on the
  terminal) is a host, and hosts come with the journal.
- **No change to how effects run or load.**

## DESIGN
- **First pass:** `Reading` gains `effects: Effect[]`. `.effect` is read like `.function`, but
  appends to `effects` and doesn't change the current function. A duplicate name is found here.
- **`Pending` gains `Effect(u8, string, Token)`:** the register, the effect's name and its token
  for errors. The second pass turns it into `Instr.Effect` by looking the name up, the same way
  `Call` is resolved.
- **Effects and functions have separate names:** an effect may share a name with a function,
  since `EFFECT` and `CALL` each look only in their own section.

## TESTS
- [ ] After the split, before any new code: all 215 tests pass.
- [ ] `test/assembler_test.la`: `.effect` lines build the effects section in order; an `EFFECT`
      before its `.effect` line; a `.effect` line inside a function doesn't end the function;
      each new error, with its line and column; an effect and a function sharing a name.
- [ ] `test/disassembler_test.la`: a program with effects prints its `.effect` lines and `EFFECT`
      by name, and round-trips (with and without an `.entry` line).
- [ ] `test/runner_test.la`: `Unanswered("approve")` with the lines printed before it.
- [ ] `test/examples_test.la`: `approve.dasm` assembles, and running it is refused with
      `Unanswered`.

## ACCEPTANCE
- [ ] The objective's three bullets, as tests.
- [ ] `src/asm_reader.la` and every other file at or under 500 lines.
- [ ] `lughac test` passes; `lughac fmt --check` is clean
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated where they change

## CALLS MADE IN DISCOVERY (for review)
- **`.effect NAME PARAMS` mirrors `.function NAME PARAMS REGISTERS`,** minus the registers.
- **`.effect` may come anywhere,** because an effect belongs to the program; the disassembler
  prints them all together at the top, so its text reads in one way.
- **Effects may be used before they're declared,** like functions, so text can be written in any
  order.
- **Separate names for effects and functions,** since nothing reads one where the other is meant.
- **The split moves single-operand readers,** the part of the reader that knows nothing about
  lines or functions, so the new module has one clear job.
