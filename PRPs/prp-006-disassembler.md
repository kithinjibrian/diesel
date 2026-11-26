## FEATURE: Programs print back as assembly text

## OBJECTIVE
Any program that loads prints as the assembly text of decision 13, which assembles back to the
same program:

```lugha
let p = assembler.assemble(source).unwrap();
let text = disassembler.disassemble(p).unwrap();
assembler.assemble(text)       // Ok(p): the same program
```

For the factorial program, `text` is:

```
.function main 0 1
    LOADK    r0, 10
    CALL     r0, fact
    PRINT    r0
    RETNIL

.function fact 1 3
    LOADK    r1, 1
    LE       r2, r0, r1
    JMPF     r2, L4
    RET      r1
L4:
    SUB      r2, r0, r1
    CALL     r2, fact
    MUL      r2, r0, r2
    RET      r2
```

A program built without names, like those in the VM's tests, prints its functions as `f0`, `f1` …
(decision 14), and still assembles back to itself.

## CONTEXT
- Read first: DECISIONS.md decisions 13 and 14, and decision 5; `src/assembler.la` and
  `src/asm_reader.la`, whose format this prints and whose `.function` and `.entry` lines change.
- Creates `src/disassembler.la` and `test/disassembler_test.la`.
- Changes `src/asm_reader.la` and `src/assembler.la` for decision 14's `.function fN` and
  `.entry fN`, and adds their tests to `test/assembler_test.la`.
- Depends on no open decision.
- Lugha you'll need, beyond earlier PRPs: format specifiers such as `"{m:<8}"` for padding
  (`lughac skill library/text`), and `Set` (`concepts/06-collections`).

## REQUIREMENTS

### Must Do
- **`public fun disassemble(p: Program): Result<string, LoadError>`** in `src/disassembler.la`.
  It runs `load`'s check first, and gives back its `LoadError` for a program that can't load;
  otherwise the text, laid out as DESIGN says.
- **Decision 14 in the assembler:**
  - `.function fN P R` is accepted when `N` is the function's own number, and gives it an empty
    name; any other `fN` there is `BadName`;
  - `.entry fN` makes function `N` the entry, or is `UnknownFunction("fN")` when there is none.
- **Round trip:** for every program `p` the assembler produces,
  `assemble(disassemble(p)) == Ok(p)`.

### Must NOT Do
- No printing of programs that don't load: there is no assembly text for a word that isn't an
  instruction or a jump outside its function, and `load` already says what's wrong with them.
- No comments in the output, such as instruction positions: the labels already show where jumps
  go, and the output stays exactly what the assembler reads.
- No other change to the format of decision 13.

## DESIGN

**Layout:**
- `.entry NAME` first, but only when the entry isn't the function printed as `main`, since
  without it the assembler takes `main`.
- Each function: its `.function NAME PARAMS REGISTERS` line, then its instructions, each
  indented four spaces with its mnemonic padded to 8 characters (`LOADBOOL`, the longest, still
  gets one space after it), operands separated by `, `. A blank line between functions. The text
  ends with a line break.
- `LOADK` prints the constant's value: `10`, `-3`, `true`, `false`, `nil`.
- `CALL` prints the function's printed name.
- A label `LN:` on its own line comes before every instruction some jump lands on, `N` being its
  position in the function; jumps print the label. Since the program loaded, every jump lands
  inside its function, so a distance is never printed.

**Printed names** (decision 14), worked out once for the whole program before printing: a
function's name from the names section is used when it is a valid name (the assembler's rule) and
no earlier function printed it; otherwise the function prints as `fN`. The assembler's name check
is shared, so the two can't disagree; it moves out of `asm_reader` into a function both use.

**Why the round trip holds:** the assembler builds the constants section in first-use order, and
the disassembler prints instructions in order, so reassembling builds the same section. Labels
are printed only where jumps land, and reassembled into the same distances. Empty names stay
empty through `fN`.

A program built by hand, not by the assembler, may assemble back slightly differently: constants
no `LOADK` uses are dropped, and the rest are renumbered in first-use order. It runs the same.

## TESTS
In `test/disassembler_test.la`:

- [ ] The factorial program prints as the text in OBJECTIVE, exactly.
- [ ] Round trips: the factorial, every instruction, `.entry`, the `is_even`/`is_odd` pair.
- [ ] Each kind of `LOADK` value prints: positive, negative, `true`, `false`, `nil`.
- [ ] Labels: one for each instruction jumped to, one label for two jumps to the same place, a
  label at position 0, none where nothing jumps.
- [ ] `.entry` is printed only when the entry isn't `main`.
- [ ] Names: a program with no names section prints `f0`, `f1`; an empty name, `r1`, `two words`
  and a second `main` print as `fN`; such a program assembles back to itself.
- [ ] A program that doesn't load gives its `LoadError`.

In `test/assembler_test.la` (or a new test file, if it would pass 500 lines):

- [ ] `.function f0 …` as the first function gives an empty name; `.function f3 …` as the first is
  `BadName("f3")`.
- [ ] `.entry f1` makes function 1 the entry; `.entry f9` with two functions is
  `UnknownFunction("f9")`.

## ACCEPTANCE
- [ ] Every test above passes with `lughac test`, and all earlier ones still do.
- [ ] `lughac fmt --check` is clean, with no warnings.
- [ ] Every `public` item has a `/** … */` doc comment; `src/disassembler.la` starts with a module
  comment.
- [ ] Every file is at most 500 lines.

## CALLS MADE FOR REVIEW
- **`disassemble` takes a `Program` and checks it with `load`,** rather than taking a `Loaded`:
  a `Loaded` keeps no names, and the check means every constant, call and jump the printer meets
  is valid, so it never has to print something the assembler couldn't read back.
- **Decision 14's `fN`,** not invented names, for functions without a usable name: reasons in the
  decision.
- **Labels are `LN`, after the position they mark,** so a reader can count to it and two jumps to
  one place share a label. They can't clash with anything: labels and functions are named apart.
- **Mnemonics padded to 8,** so operands line up down a function.
- **The assembler's name check moves** where both the reader and the disassembler can use it, so
  "a name the text can use" has one definition.
- **The round trip is exact for assembled programs** and "runs the same" for hand-built ones, as
  DESIGN explains, rather than making the disassembler print a constants section the format has
  no place for.
