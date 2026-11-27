## FEATURE: Records and arrays as values, so data from outside keeps its names across versions

## OBJECTIVE
A program can hold structured values: **records**, whose fields are found by name, and **arrays**,
whose elements are found by position. Answers from the world come in as records, and code fixed
later reads an old answer by name, so it finds the field or faults, never reading the wrong one:

```
.effect order 1 read                  ; answers {amount: 400, currency: "EUR"}
.effect refund 2 change identity 0

.function main 0 4
    LOADK   r0, 8812
    EFFECT  r0, order                 ; r0 = the order, a record
    LOADK   r2, "amount"
    GETF    r1, r0, r2                ; r1 = r0.amount
    LOADK   r0, 8812
    EFFECT  r0, refund                ; refund(8812, 400)
    RETNIL
```

```
$ lughac run examples/host.la -- answer examples/order_fields.dasm o 0 '{"amount": 400, "currency": "EUR"}'
effect 1 waits: refund(8812, 400), key refund/8812; saved to o.record
```

## CONTEXT
- **Agreed in discussion:** records in the VM, not only arrays, because values cross versions in
  diesel: the journal keeps answers and arguments as recorded, and replay gives them to code fixed
  later. By position, a field added in v2 shifts the old answer's elements and v2 silently reads
  the wrong one; by name, it finds the field or faults. Arrays are for lists. Maps and sum types
  stay with languages (a sum type is a record with a `tag` field).
- Read first: decision 23 (replay), 28 and 36 (provenance); `src/value.la`, `src/bytes.la`,
  `src/text.la` (how instruction work lives outside the VM), `src/instr.la`.
- **`src/vm.la` is at 497 lines. Proposed split, part of this PRP:** building a `Request` from an
  effect's declaration and its arguments (`request_for`, about 35 lines) moves to `src/stops.la`
  as `Request.for_effect`; the new instructions' work goes in `src/compound.la`, as text's does in
  `src/text.la`, the VM calling it from one match arm.
- Changes `src/value.la`, `src/bytes.la`, `src/instr.la`, `src/stops.la`, `src/vm.la`,
  `src/labels.la`, `src/text.la`, `src/snapshot.la`, `src/journal_bytes.la`, the assembler's and
  disassembler's mnemonic tables, `examples/host.la`; adds `src/compound.la`,
  `src/json_values.la`, `test/compound_test.la`, `test/json_values_test.la`,
  `examples/order_fields.dasm`, `examples/order_fields_v2.dasm`.
- Depends on decisions 15–36, all resolved.

## REQUIREMENTS

### Must Do
- **Values:** `Arr(Value[])` and `Rec(Field[])`, `Field { name, value }`. Both immutable: an
  instruction that changes one makes a new value, so a value in the journal never changes after
  it is recorded. A record's fields are kept sorted by name, so two records with the same fields
  are equal and save to the same bytes, whatever order they were built in.
- **Instructions** (opcodes 26–33, all ABC):
  - `NEWARR rA`: an empty array. `APPEND rA, rB`: `rA` with `rB` added at the end.
    `GETI rA, rB, rC`: element `rC` of array `rB`. `SETI rA, rB, rC`: `rA` with element `rB`
    replaced by `rC`.
  - `NEWREC rA`: an empty record. `SETF rA, rB, rC`: `rA` with field named by string `rB` set to
    `rC`, added if new. `GETF rA, rB, rC`: field named by string `rC` of record `rB`.
    `HASF rA, rB, rC`: whether record `rB` has a field named `rC`, so new code can read an old
    answer that lacks a field it added.
  - `LEN` also gives an array's length and a record's number of fields; `EQ` compares arrays and
    records by contents; `STR` and `PRINT` write them as `[1, 2]` and
    `{amount: 400, currency: "EUR"}`, strings inside quoted.
- **Faults,** never panics: `NotAnArray`, `NotARecord`, `NotAString` (a field name),
  `OutOfRange(index, length)`, `NoField(name)`, `TooBig` (an array over 65 536 elements, a record
  over 1 024 fields, or values nested over 32 deep).
- **Provenance:** one label per register, as now, covering the whole value. Every new instruction
  writes `rA` from the registers it reads, through `labels.data`, so branches and the marking at
  meeting points apply unchanged.
- **Saving:** new value tags in `src/bytes.la`, read back with the same limits as running: a
  saved run or journal that breaks them is refused, never a panic. Saved runs and journals move
  to their next formats.
- **JSON at the boundary** (`src/json_values.la`, using `std.json`, no capabilities): JSON to a
  value (objects to records, arrays to arrays, integers, strings, booleans, `null` to nil; a
  fraction refused) and back. The example host reads an answer starting with `{` or `[` as JSON.
- **Examples:** `examples/order_fields.dasm`, the objective; `examples/order_fields_v2.dasm`
  reads a `customer` field when the answer has one (`HASF`), so a run started under v1 moves to v2
  by replay and still refunds the right amount.

### Must NOT Do
- **No labels per field or element:** a value's label covers all of it. Never looser, sometimes
  stricter: taking one field from a record built from an untrusted and a trusted answer still
  carries both. Finer labels are a later step if a program needs them.
- **No maps, no sum types, no field paths in `identity`:** an effect's identity names whole
  arguments, as now.
- **No record or array constants:** they are built by instructions; `LOADK` loads scalars.
- **No shapes declared on effects:** answers carry their own names.

## DESIGN
- **Why records in the VM:** see the agreed point above; it is the one place where data outlives
  the code that reads it.
- **Why field names come from registers, not instruction fields:** an instruction has three 8-bit
  fields, too few to name any constant; a name loaded with `LOADK` keeps instructions small, and a
  name's label joins the result like any read.
- **Why immutable values:** the journal and replay compare arguments and answers; a value that
  could change after it is recorded would break both. Lugha's reference counting makes copying
  only on change cheap.
- **Why sorted fields:** equality, fingerprints of saved bytes, and replay's comparison of
  arguments must not depend on the order a program happened to set fields in.

## TESTS
- [x] `test/compound_test.la`: each instruction's happy path and each fault; values unchanged in
      other registers after `APPEND`, `SETI`, `SETF`; two records built in different orders equal;
      `LEN`, `EQ`, `STR`, `PRINT`; the limits; a label carried through `GETF` and through a branch
      not taken that would have set a field; a run holding records saves and restores, and every
      one-byte change of it restores soundly or is refused.
- [x] `test/json_values_test.la`: JSON to values and back; a fraction and over-deep JSON refused.
- [x] `test/host_test.la` or `test/replay_test.la`: a run started under `order_fields`, moved to
      `order_fields_v2` by replay, refunding the amount from the old answer.
- [x] `test/journal_test.la`, `test/snapshot_test.la`: records in arguments and answers saved and
      restored; the old formats refused.

## ACCEPTANCE
- [x] The objective's command, and the move to v2, by hand.
- [x] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [x] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated
- [x] DECISIONS.md: a decision for records and arrays.

## CALLS MADE IN DISCOVERY (for review)
- **Eight instructions, ABC form, field names from registers.**
- **Values immutable; records' fields sorted by name.**
- **One label per value** for now, safe and simpler; finer labels later if needed.
- **Limits:** 65 536 elements, 1 024 fields, 32 deep, checked when running and when restoring.
- **JSON is the boundary format** for answers in the example host.
- **The `vm.la` split above:** `request_for` to `stops.la`, the work to `compound.la`.
