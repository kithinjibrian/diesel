## FEATURE: Programs can be written as assembly text

## OBJECTIVE
A program written as text becomes a `Program`, ready for `load`:

```lugha
let source = "
.function main 0 1
    LOADK  r0, 10
    CALL   r0, fact
    PRINT  r0
    RETNIL

.function fact 1 3
    LOADK  r1, 1
    LE     r2, r0, r1
    JMPF   r2, recurse
    RET    r1
recurse:
    SUB    r2, r0, r1
    CALL   r2, fact
    MUL    r2, r0, r2
    RET    r2
";
let p = assembler.assemble(source).unwrap();
let mut machine = Vm.new(load.load(p).unwrap());
machine.run();
machine.output()      // ["3628800"]
```

and text that isn't a program is refused with the line and the reason:
`line 11: no label "recurse" in function fact`.

## CONTEXT
- Read first: DECISIONS.md decision 13 (the text format), and decisions 3, 5 and 11; `src/instr.la`
  (`encode`), `src/program.la`.
- Creates `src/assembler.la` and `test/assembler_test.la`.
- Changes `src/program.la` (the names section) and the five places tests build a `Program`
  (`test/load_test.la`, `test/vm_test.la`, `test/calls_test.la`), which gain `names: []`.
- Depends on no open decision.
- Lugha you'll need, beyond earlier PRPs: `Map` (`lughac skill concepts/06-collections`), and the
  string methods `lines`, `split`, `trim`, `starts_with`, `ends_with`, `slice` and `parse_i64`
  (`library/text`).

## REQUIREMENTS

### Must Do
- **`Program` gains `public names: string[]`**: function names by number, for people only.
  `load` and the VM don't read it.
- **`public fun assemble(text: string): Result<Program, AsmError>`** in `src/assembler.la`, reading
  the format of decision 13 in full:
  - comments, blank lines, indentation;
  - `.function NAME PARAMS REGISTERS`, and `.entry NAME`; without `.entry`, the function `main`;
  - all 20 instructions with their operands;
  - `LOADK` values (integers, `true`, `false`, `nil`) gathered into the constants section, each
    value once, in the order first used;
  - `CALL` by name or `fN`, forward references included;
  - jumps by label or signed distance, labels before or after the jump;
  - the names section filled from the `.function` lines.
- **`public struct AsmError`** (`line: i64`, `problem: AsmProblem`) and **`public enum
  AsmProblem`** with `Display`, as in DESIGN. Lines count from 1.
- The first problem found is the one returned, in line order.

### Must NOT Do
- No checks `load` makes: a register past the function's count, too many parameters, a function
  that can run off its end. The assembler only refuses text it can't turn into a `Program`; `load`
  judges the `Program`.
- No disassembler: that is PRP-006, with the same format.
- No changes to `load` or the VM beyond what the names section needs (none).

## DESIGN

**Two passes.** A `CALL` may name a function written later, and a jump may name a label further
down, so the assembler can't encode every instruction as it reads it:

1. **First pass:** read every line into a list of parsed lines, and record each function's name
   and number, and each label's position within its function. Every error about the shape of a
   line (an unknown mnemonic, a bad register, a wrong operand count) is found here.
2. **Second pass:** encode each instruction, now that every name and label is known: work out jump
   distances, look up functions, and add `LOADK` values to the constants section.

**A jump's distance from a label** is the label's position minus the jump's position minus one,
since distances count from the instruction after the jump (decision 5).

**Failures, by line:**

| `AsmProblem` | When |
| --- | --- |
| `UnknownMnemonic(string)` | a word that isn't one of the 20 instructions |
| `UnknownDirective(string)` | a line starting with `.` that isn't `.function` or `.entry` |
| `OperandCount(string, i64, i64)` | the mnemonic, how many operands it takes, how many were given |
| `BadOperand(string, string)` | what was expected (`"a register"`, `"a value"`, `"a label or a distance"` …) and the text found |
| `BadName(string)` | a function or label name that isn't letters, digits and `_`, starts with a digit, or is shaped like an operand |
| `BadFunctionLine` | a `.function` line without a name and two counts that fit a `u16` |
| `OutsideFunction` | an instruction or label before the first `.function` |
| `DuplicateFunction(string)` | two functions with one name |
| `DuplicateLabel(string)` | one label twice in a function |
| `UnknownLabel(string, string)` | the label, and the function it was looked for in |
| `UnknownFunction(string)` | a `CALL` or `.entry` naming no function |
| `JumpTooFar(i64)` | a distance outside what `JMPF` (16 bits) or `JMP` (24 bits) can hold |
| `TooManyConstants` | more than 65 536 different values |
| `NoEntry` | no `.entry`, and no function called `main`; its line is the last line |

`Display` reads like `line 11: no label "recurse" in function fact`.

**Names shaped like operands** are refused (`r1`, `f2`, `k3`: a letter `r`, `f` or `k` followed only
by digits), so `CALL r0, f1` can only ever mean function number 1.

**Size.** The assembler is the biggest module so far. If `src/assembler.la` passes 500 lines, the
first pass (reading lines) moves to `src/asm_lines.la`; propose the split before making it.

## TESTS
All in `test/assembler_test.la`.

- [ ] The `fact` program from OBJECTIVE assembles, loads, runs and prints `3628800`.
- [ ] Every one of the 20 instructions assembles to the `Instr` it names.
- [ ] Comments, blank lines and indentation are ignored.
- [ ] `LOADK` builds the constants section: each value once, first use first; `true`, `false` and
  `nil` are values too; negative integers work.
- [ ] `CALL` by name, by name written later, and by `fN`.
- [ ] Jumps to labels before and after the jump, and to `+N` and `-N`; the same label name in two
  functions.
- [ ] `.entry` names the entry; without it, `main` is the entry, wherever it is written.
- [ ] The names section holds every function's name in order.
- [ ] One test per `AsmProblem`, each checking the line number.
- [ ] A jump to a label too far for `JMPF` is `JumpTooFar`.
- [ ] `AsmError`'s text.
- [ ] Earlier tests pass with `names: []` added.

## ACCEPTANCE
- [ ] Every test above passes with `lughac test`, and all earlier ones still do.
- [ ] `lughac fmt --check` is clean, with no warnings.
- [ ] Every `public` item has a `/** … */` doc comment; `src/assembler.la` starts with a module
  comment.
- [ ] Every file is at most 500 lines.
- [ ] No text, however wrong, makes the assembler panic: every failure is an `AsmError`.

## CALLS MADE FOR REVIEW
- **The assembler and the disassembler are two PRPs,** this one first: it is the larger, and it's
  the one that lets you write programs; the disassembler then prints them back in the same format.
- **Names live in `Program.names`,** a section of their own as decision 3 foresaw, rather than a
  field on `Function`: names are for people, and the sections the VM uses stay as they are.
- **The assembler doesn't check what `load` checks,** so each rule lives in one place; an
  assembled program still goes through `load` before it runs.
- **Mnemonics are capitals only,** as in every table so far; lower case is an unknown mnemonic.
- **Two passes over a list of parsed lines** rather than reading the text twice, so each line is
  split and checked once, and the second pass only resolves names.
- **The entry is `main` by default,** with `.entry` to choose another, so the common case needs no
  directive.
