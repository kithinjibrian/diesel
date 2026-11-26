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

and text that isn't a program is refused with where and why:
`line 11, column 16: no label "recurse" in function fact`.

## CONTEXT
- Read first: DECISIONS.md decision 13 (the text format), and decisions 3, 5 and 11; `src/instr.la`
  (`encode`), `src/program.la`.
- Creates `src/asm_error.la`, `src/asm_lexer.la`, `src/assembler.la`, `test/asm_lexer_test.la`
  and `test/assembler_test.la`.
- Changes `src/program.la` (the names section) and the five places tests build a `Program`
  (`test/load_test.la`, `test/vm_test.la`, `test/calls_test.la`), which gain `names: []`.
- Depends on no open decision.
- Lugha you'll need, beyond earlier PRPs: `Map` (`lughac skill concepts/06-collections`);
  `chars`, `char` tests such as `is_digit` and `is_alphabetic`, and `parse_i64`
  (`library/text`).

## REQUIREMENTS

### Must Do
- **`Program` gains `public names: string[]`**: function names by number, for people only.
  `load` and the VM don't read it.
- **A lexer,** `public fun lex(text: string): Result<Token[], AsmError>` in `src/asm_lexer.la`,
  turning text into tokens as DESIGN describes, each with its line and column.
- **`public fun assemble(text: string): Result<Program, AsmError>`** in `src/assembler.la`, which
  lexes the text and then reads the tokens, never the raw text, covering the format of decision 13
  in full:
  - comments, blank lines, indentation;
  - `.function NAME PARAMS REGISTERS`, and `.entry NAME`; without `.entry`, the function `main`;
  - all 20 instructions with their operands;
  - `LOADK` values (integers, `true`, `false`, `nil`) gathered into the constants section, each
    value once, in the order first used;
  - `CALL` by name or `fN`, forward references included;
  - jumps by label or signed distance, labels before or after the jump;
  - the names section filled from the `.function` lines.
- **`public struct AsmError`** (`line: i64`, `column: i64`, `problem: AsmProblem`) and **`public
  enum AsmProblem`** with `Display`, as in DESIGN, in `src/asm_error.la`. Lines and columns count
  from 1.
- The first problem found is the one returned, in the order of the text.

### Must NOT Do
- No checks `load` makes: a register past the function's count, too many parameters, a function
  that can run off its end. The assembler only refuses text it can't turn into a `Program`; `load`
  judges the `Program`.
- No disassembler: that is PRP-006, with the same format.
- No changes to `load` or the VM beyond what the names section needs (none).

## DESIGN

**Three stages, each reading only what the one before it produced:** the lexer turns characters
into tokens, the first pass turns tokens into functions and labels, and the second pass turns
those into a `Program`. Errors live in a module of their own, `asm_error`, which every stage
imports, so no stage imports a later one.

**The lexer** walks the text one character at a time and produces tokens:

```lugha
public enum Kind {
    Name(string),        // letters, digits and `_`, not starting with a digit: ADD, r2, fact, true
    Directive(string),   // `.` and a name: `.function` is Directive("function")
    Int(i64, bool),      // digits with an optional `+` or `-`; the bool says whether a sign was written
    Comma,
    Colon,
    Newline,
}

public struct Token {
    kind: Kind,
    line: i64,
    column: i64,
}
```

- Spaces, tabs and `\r` separate tokens and are otherwise skipped.
- `;` and everything after it on its line are skipped.
- Every `\n` is a `Newline`, and the list always ends with one, so the parser can treat every line
  the same way, the last included.
- The lexer doesn't know what any name means: `ADD`, `r2`, `true` and `fact` are all `Name`s. The
  parser decides.
- A sign is kept separate from the number's value because a jump distance must be written with
  its sign (`+3`), while a `LOADK` value need not be.

**Two passes.** A `CALL` may name a function written later, and a jump may name a label further
down, so the assembler can't encode every instruction as it reads it:

1. **First pass:** read the tokens line by line, up to each `Newline`, into a list of parsed
   lines, and record each function's name and number, and each label's position within its
   function. Every error about the shape of a line (an unknown mnemonic, a bad register, a missing
   comma, a wrong operand count) is found here.
2. **Second pass:** encode each instruction, now that every name and label is known: work out jump
   distances, look up functions, and add `LOADK` values to the constants section.

**A jump's distance from a label** is the label's position minus the jump's position minus one,
since distances count from the instruction after the jump (decision 5).

**Failures, each at a line and column:**

| `AsmProblem` | When |
| --- | --- |
| `UnexpectedCharacter(char)` | a character no token starts with, such as `@`, or a sign with no digits after it |
| `NumberTooBig(string)` | digits that don't fit in an `i64` |
| `UnknownMnemonic(string)` | a word that isn't one of the 20 instructions |
| `UnknownDirective(string)` | a line starting with `.` that isn't `.function` or `.entry` |
| `OperandCount(string, i64, i64)` | the mnemonic, how many operands it takes, how many were given |
| `Expected(string, string)` | what was expected (`"a register"`, `"a value"`, `"a comma"`, `"the end of the line"` …) and the token found |
| `BadName(string)` | a function or label name that isn't letters, digits and `_`, starts with a digit, or is shaped like an operand |
| `BadFunctionLine` | a `.function` line without a name and two counts that fit a `u16` |
| `OutsideFunction` | an instruction or label before the first `.function` |
| `DuplicateFunction(string)` | two functions with one name |
| `DuplicateLabel(string)` | one label twice in a function |
| `UnknownLabel(string, string)` | the label, and the function it was looked for in |
| `UnknownFunction(string)` | a `CALL` or `.entry` naming no function |
| `JumpTooFar(i64)` | a distance outside what `JMPF` (16 bits) or `JMP` (24 bits) can hold |
| `TooManyConstants` | more than 65 536 different values |
| `NoEntry` | no `.entry`, and no function called `main`; at the end of the text |

`Display` reads like `line 11, column 16: no label "recurse" in function fact`. Each `Kind` has a
`Display` too (`a comma`, `the name "fact"`), so `Expected` can say what it found.

**Names shaped like operands** are refused (`r1`, `f2`, `k3`: a letter `r`, `f` or `k` followed only
by digits), so `CALL r0, f1` can only ever mean function number 1.

**Size.** With the lexer and the errors in their own modules, `src/assembler.la` holds the two
passes. If it still passes 500 lines, propose a split before making it.

## TESTS
The lexer's, in `test/asm_lexer_test.la`:

- [ ] Each kind of token, with its line and column.
- [ ] Comments and spacing are skipped; a comment-only line still gives its `Newline`.
- [ ] Signs: `3`, `+3` and `-3` give `Int(3, false)`, `Int(3, true)` and `Int(-3, true)`.
- [ ] The list ends with a `Newline` whether or not the text does.
- [ ] `@` and a lone `-` are `UnexpectedCharacter`; a 20-digit number is `NumberTooBig`.

The assembler's, in `test/assembler_test.la`:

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
- [ ] One test per `AsmProblem` the passes find, each checking the line and column.
- [ ] A missing comma (`ADD r2 r0, r1`) and a label with an instruction after it on one line are
  `Expected`.
- [ ] A jump to a label too far for `JMPF` is `JumpTooFar`.
- [ ] `AsmError`'s text.
- [ ] Earlier tests pass with `names: []` added.

## ACCEPTANCE
- [ ] Every test above passes with `lughac test`, and all earlier ones still do.
- [ ] `lughac fmt --check` is clean, with no warnings.
- [ ] Every `public` item has a `/** … */` doc comment; each new file starts with a module comment.
- [ ] Every file is at most 500 lines.
- [ ] No text, however wrong, makes the lexer or the assembler panic: every failure is an
  `AsmError`.
- [ ] No stage imports a later one: the lexer doesn't import the assembler.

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
- **A lexer before the passes,** rather than splitting lines on commas: strings will come, and
  `LOADK r0, "a; b, c"` would break any split on `;` or `,`. It also gives every error a column,
  keeps the rules for names and numbers in one place, and is practice for the front end's lexer.
- **Errors in their own module** (`asm_error`), so the lexer and the assembler can both use them
  without the lexer importing the assembler.
- **The lexer knows no meanings:** registers, mnemonics and `true` are all names to it, so adding
  an instruction never touches the lexer.
