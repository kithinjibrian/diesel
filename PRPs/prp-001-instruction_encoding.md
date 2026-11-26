## FEATURE: Instructions encode into 32-bit words and decode back

## OBJECTIVE
Every instruction of the first instruction set can be turned into its 32-bit word and back:

```lugha
import diesel.instr { Instr };

instr.encode(Instr.Add(2, 0, 1))      // Ok(0x01000205)
instr.decode(0xFFFC0210)               // Ok(Instr.JumpIfFalse(2, -4))
instr.decode(0)                        // Err(DecodeError.UnknownOpcode(0))
```

Nothing runs yet: this is the layer the load-time check, the run loop and the disassembler are
built on.

## CONTEXT
- Read first: DECISIONS.md decisions 3, 5, 6, 11 and 12 (the instructions, their formats and
  opcode numbers); `docs/CODE_STYLE.md`.
- Creates `src/instr.la` and `test/instr_test.la`. Changes `src/lib.la`.
- Removes the scaffold's `greet`: `src/lib.la`'s function, `test/diesel_test.la` and
  `examples/hello.la`.
- Depends on no open decision.
- Lugha you'll need: enums with payloads and `match` (`lughac skill concepts/03-structs-and-enums`,
  `concepts/04-match-and-patterns`), `Result` and `?` (`concepts/05-errors`), the integer
  operators `& | << >>` and `truncate`, `as`, `try_into` (`concepts/01-values-and-types`,
  `library/numbers-time-random`), modules and `public` (`concepts/13-modules-and-packages`), and
  `@test` (`tasks/testing`).

## REQUIREMENTS

### Must Do
- `public enum Instr` with one variant per instruction, 20 in all, whose payloads hold the
  operands with types that fit their fields exactly:
  - registers (`A`, `B`, `C`): `u8`;
  - a constant or function number (`Bx`): `u16`;
  - `JMPF`'s distance (`sBx`): `i16`;
  - `JMP`'s distance (`sJ`): `i32`, since Lugha has no 24-bit integer;
  - `LOADBOOL`'s value: `bool`.
- `public fun encode(i: Instr): Result<u32, EncodeError>`: the word for an instruction, laid out
  as decision 11 says, unused fields zero.
- `public fun decode(word: u32): Result<Instr, DecodeError>`: the instruction a word holds.
- `public enum EncodeError` and `public enum DecodeError`, each with `Display`, covering every
  failure below.
- `src/lib.la` keeps only its module comment, saying what diesel is. Tests reach the new module
  with `import diesel.instr;`, which needs no re-export.
- Decoding a word and encoding the result gives back the same word, for every valid word.

### Must NOT Do
- No run loop, no `Value`, no program or sections: later PRPs.
- No text form of instructions (`ADD r2, r0, r1`): that is the disassembler's PRP, and its format
  is still open.
- No panics: every bad input is an error value.

## DESIGN

**Why an enum, when instructions are stored as words?** The word is how an instruction is
*stored*; `Instr` is how the rest of the VM *reads* it. Decoding once into an enum lets the
load-time check, the run loop and the disassembler `match` on named instructions instead of
repeating shifts and masks. Storage stays words, as decision 11 says.

**Failures:**

| Error | When |
| --- | --- |
| `EncodeError.JumpTooFar(i32)` | a `JMP` distance outside −8 388 608 … 8 388 607 (24 bits signed) |
| `DecodeError.UnknownOpcode(u8)` | the opcode is 0 or above 20 |
| `DecodeError.UnusedField(u8)` | a field the instruction doesn't use isn't zero; the payload is the opcode |
| `DecodeError.BadBool(u8)` | `LOADBOOL`'s `B` is neither 0 nor 1; the payload is `B` |

`JMP` is the only instruction whose payload type is wider than its field, so it's the only one
`encode` can refuse.

**Signed fields** are two's complement. To encode, take the low 16 (or 24) bits of the number. To
decode, read the field and sign-extend it: for 16 bits, `truncate<i16>()` reads the bits as
signed. Lugha has no 24-bit type, so `sJ` needs a step of your own: if the field's top bit
(bit 23) is set, the number is negative, and subtracting 2²⁴ (16 777 216) gives its value.

## TESTS
All in `test/instr_test.la`.

- [ ] `ADD r2, r0, r1` encodes to `0x01000205`, and decodes back.
- [ ] `JMPF r2, -4` encodes to `0xFFFC0210`, and decodes back.
- [ ] `LOADK r1, k3` encodes to `0x00030102`.
- [ ] `0x0201000C` decodes to `LT r0, r1, r2`.
- [ ] Every one of the 20 instructions survives encode then decode unchanged (one test each, or one
  test with a list).
- [ ] Signed edges: `JMPF` with −32 768 and 32 767; `JMP` with −8 388 608, 8 388 607, −1 and 0.
- [ ] `JMP` with 8 388 608 and with −8 388 609 is `EncodeError.JumpTooFar`.
- [ ] Opcode 0 and opcode 21 are `DecodeError.UnknownOpcode`.
- [ ] `MOVE` with a non-zero `C`, and `RETNIL` with a non-zero `A`, are `DecodeError.UnusedField`.
- [ ] `LOADBOOL` with `B` = 2 is `DecodeError.BadBool(2)`.
- [ ] Each error's `Display` text says what's wrong in a sentence.

## ACCEPTANCE
- [ ] Every test above passes with `lughac test`.
- [ ] `lughac fmt --check` is clean.
- [ ] Every `public` item has a `/** … */` doc comment; `src/instr.la` starts with a module comment.
- [ ] `src/instr.la` and `test/instr_test.la` are each at most 500 lines.
- [ ] The scaffold's `greet`, its test and `examples/hello.la` are gone.

## CALLS MADE FOR REVIEW
- **An `Instr` enum as the decoded form,** beside the words as storage: reasons in DESIGN.
- **`JMP` holds an `i32`,** and `encode` returns a `Result` because of it; every other payload type
  fits its field exactly, so no other instruction can fail to encode.
- **The scaffold's `greet` goes** rather than staying beside the VM, since nothing will use it.
- **One module, `instr`,** for the enum, encoding and decoding: they change together, and the file
  should stay well under 500 lines.
