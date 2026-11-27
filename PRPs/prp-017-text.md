## FEATURE: Text is a value: programs load, join, measure, compare and print strings, and pass them to effects

## OBJECTIVE
A program can say what it did in words, and send text to the world:

```
.effect email 2 irreversible identity 0

.function main 0 4
    LOADK   r0, 400
    STR     r1, r0                 ; r1 = "400"
    LOADK   r2, "Refunded $"
    CONCAT  r2, r2, r1             ; r2 = "Refunded $400"
    PRINT   r2                     ; prints: Refunded $400
    LOADK   r0, "ann@example.com"
    MOVE    r1, r2
    EFFECT  r0, email              ; email("ann@example.com", "Refunded $400")
    RETNIL
```

and the rules stay deterministic: strings compare by their bytes, `LEN` counts characters, and a
string past 1 MiB is a fault, not a machine-dependent crash.

## CONTEXT
- Read first: decision 1 ("floats and strings come later, each in a round of its own"), decisions
  6–8 (arithmetic, faults, truthiness), 20 and 21 (saved runs and journals); DURABILITY.md §9
  question 5 (which values are deterministic).
- Changes `src/value.la`, `src/instr.la`, `src/vm.la`, `src/load.la` (nothing, if constants need no
  check), `src/bytes.la`, `src/snapshot.la`, `src/journal.la`, `src/asm_lexer.la`,
  `src/asm_reader.la`, `src/disassembler.la`, `src/fingerprint.la`; adds `src/text.la` (the string
  instructions' work, to keep `vm.la` within its size).
- Depends on decisions 1–24, all resolved. Records, the other half of "describe an order", are the
  next PRP.

## REQUIREMENTS

### Must Do
- **`Value.Str(string)`:** UTF-8 text. Its kind is `string`; it prints as its text, without quotes.
  Like every value it is false only if it is `false` or `nil`: `""` is true.
- **String constants:** the constants section holds strings; `LOADK rA, "text"` loads one.
- **Three instructions:**

  | Opcode | Instruction | Format | Does |
  | --- | --- | --- | --- |
  | 22 | `CONCAT` | ABC | `rA = rB` joined with `rC`; both must be strings |
  | 23 | `LEN` | ABC | `rA` = the number of characters (Unicode scalar values) in `rB`, which must be a string; `C` unused |
  | 24 | `STR` | ABC | `rA` = the text of any value `rB`, as `PRINT` writes it; `C` unused |

- **Comparisons:** `EQ` already compares any two values (a string equals only an equal string).
  `LT` and `LE` take two ints, as now, or two strings, compared byte by byte; anything else is the
  existing `NotAnInt` fault, renamed `WrongKinds(name, b, c)` and reading
  `{name} needs two ints or two strings, but r{b} holds {kind} {v} and r{c} holds {kind} {v}`.
  `ADD` and the other arithmetic stay ints only.
- **A limit:** a string longer than 1 MiB (1 048 576 bytes) made by `CONCAT` or `STR` is the fault
  `TooLong(name)`, `{name} made a string over 1 MiB`. Constants are limited the same way by `load`
  (`ConstantTooLong(u16)`).
- **Bytes:** a string value is tag 4 followed by its text (length and UTF-8 bytes) wherever values
  are saved: the fingerprint, saved runs (format 3) and journals (format 2). Keys built from
  identity values use the string as it is: `email/ann@example.com`.
- **Assembly text:**
  - the lexer reads string literals: `"…"` on one line, with the escapes `\"`, `\\`, `\n` and `\t`;
    an unterminated string or an unknown escape is an error with its position;
  - `LOADK` takes a string as a value; `CONCAT`, `LEN` and `STR` are mnemonics;
  - the disassembler prints string constants with those escapes, and programs round-trip.

### Must NOT Do
- **No string indexing, slicing, searching or case:** each comes when a program needs it.
- **No numbers from text** (parsing) or formatting options.
- **No `ADD` on strings,** and no implicit conversions anywhere: `STR` is the only way from a value
  to text.
- **No records:** the next PRP.

## DESIGN
- **Characters, not bytes, for `LEN`:** a program counting `"€"` should get 1; counting scalar
  values is as deterministic as counting bytes. Comparison stays byte order, which for UTF-8 is
  also code point order, so it agrees with characters too.
- **Why a size limit:** without one, a loop doubling a string runs until the machine's memory gives
  out, at a point that depends on the machine: exactly the carve-out DURABILITY.md L4 warns about.
  A fixed limit makes it a fault every machine reports at the same instruction.
- **`text.la`** holds `concat`, `length`, `to_text` and `compare`, each returning a `Fault` on wrong
  kinds or size; `vm.la` only calls them.
- **Format versions:** saved runs become format 3 and journals format 2, since their value tags
  grow; older files are refused, as before.

## TESTS
- [ ] `test/text_test.la`: the objective's program; `CONCAT` of non-strings faults; `LEN` of
      `"héllo"` is 5 and of `""` is 0; `STR` of each kind; `LT`/`LE` on strings, on mixed kinds
      (`WrongKinds`); `EQ` of a string and an int is false; `""` is true for `JMPF`; the 1 MiB
      limit, reached by doubling in a loop.
- [ ] `test/asm_lexer_test.la` / `test/asm_effects_test.la` or a new `test/asm_text_test.la`:
      string literals with each escape, unterminated, unknown escape, round trips.
- [ ] `test/snapshot_test.la`, `test/journal_test.la`: strings survive saving; older formats are
      refused.
- [ ] `test/fingerprint_test.la`: a changed string constant changes the fingerprint.
- [ ] The simulator: a program with string effects, 200 seeds, no broken rule.

## ACCEPTANCE
- [ ] The objective's program runs as shown, in a test and by `examples/run.la` (with the email
      refused there, as the runner performs no effects).
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG and TODO updated
- [ ] DECISIONS.md: a decision for strings, replacing decision 1's "strings come later".

## CALLS MADE IN DISCOVERY (for review)
- **Three instructions,** the fewest that let a program build and send a message: join, measure,
  and turn a value into text.
- **`LT`/`LE` extended to strings, `ADD` not:** ordering strings is common and unambiguous; adding
  them would mean two things for one instruction.
- **`NotAnInt` becomes `WrongKinds`** for the comparisons, which now take two kinds; the arithmetic
  instructions keep `NotAnInt`.
- **A 1 MiB limit per string,** fixed, so running out is a fault every machine agrees on.
- **Escapes `\"`, `\\`, `\n`, `\t` only,** enough for messages; no Unicode escapes, since the text
  is UTF-8 already.
