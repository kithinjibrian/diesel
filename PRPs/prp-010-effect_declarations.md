## FEATURE: Every effect declares its kind and what identifies it, and `load` checks both

## OBJECTIVE
An effect says what kind of thing it does to the world, and which of its arguments make one use
of it the same as another:

```
.effect quote   1 read                     ; safe to repeat
.effect status  2 set                      ; writing it again repairs it
.effect refund  2 change identity 0        ; one refund per order: argument 0
.effect email   2 irreversible identity 0 1 ; one email per customer and subject

.function main 0 2
    LOADK   r0, 8812
    LOADK   r1, 40
    EFFECT  r0, refund
    RETNIL
```

- `load` refuses a declaration that makes no sense: an identity argument the effect doesn't take,
  one named twice, a `read` with an identity, a name the text can't write.
- The request the VM yields carries the kind and the identity's values, so a host knows what it's
  being asked to do without the program: for `EFFECT r0, refund` above,
  `Request { effect: 2, name: "refund", kind: Change, args: [8812, 40], identity: [8812] }`.

Nothing is enforced while running yet: that is the journal's job. This PRP makes the declarations
exist, checked, and visible to whoever runs the program.

## CONTEXT
- Read first: DURABILITY.md L1 (what an effect declares) and P27 (an effect's identity), F31
  (business identity) and F38 (set versus change) in THOUGHT_EXPERIMENTS.md; decisions 17 and 18.
- Changes `src/program.la`, `src/load.la`, `src/vm.la`, `src/asm_reader.la`, `src/asm_error.la`,
  `src/disassembler.la`; every `Effect { … }` in the tests (16) and every `.effect` line in tests and
  `examples/approve.dasm`.
- Depends on decisions 15–18, all resolved. Resolves the naming limit decision 18 left open.

## REQUIREMENTS

### Must Do
- **Four kinds,** `EffectKind`, with `Eq`:

  | Kind | Means | What a host may do |
  | --- | --- | --- |
  | `Read` | changes nothing outside | repeat it freely |
  | `Set` | writes a value: "this record is X" | repeat it with its key; a fix repairs it by writing again |
  | `Change` | changes by an amount or creates something: a refund, a charge | repeat it only with its key; only a compensation repairs it |
  | `Irreversible` | can't be recognised as a repeat: an email, a text message | never repeat it; at most once |

- **`Effect` gains `kind: EffectKind` and `identity: u16[]`:** the positions of the arguments whose
  values identify one use of the effect, in the order written. An empty identity means the effect
  has no identity of its own, and a host falls back to the run and the effect's place in it.
- **`load` checks each effect,** after the checks it makes now, with new `Problem`s:
  - `BadEffectName(string)`: a name the text can't write (the same rule as a function's name), so
    every loadable program prints back as text that assembles;
  - `IdentityOutside(string, u16)`: an identity position past the effect's parameters;
  - `IdentityTwice(string, u16)`: a position named twice;
  - `ReadWithIdentity(string)`: a `read` with an identity, which a read never needs.
- **`Request` gains `kind: EffectKind` and `identity: Value[]`:** the values of the identity
  arguments, in the declared order.
- **Text:** `.effect NAME PARAMS KIND` with `KIND` one of `read`, `set`, `change`, `irreversible`,
  optionally followed by `identity` and one or more argument positions.
  - The kind is required: an effect whose kind nobody wrote is exactly the rule agents break.
  - Errors: `BadEffectLine` keeps its meaning for a malformed line, with its message updated to
    name the kind; `UnknownKind(string)` for a word that isn't a kind.
- **The disassembler** prints the kind, and `identity` with its positions when there are any.
  Programs round-trip as before.

### Must NOT Do
- **No enforcement while running:** the VM doesn't count, refuse or remember effects. Keys,
  retries and refusing a second use of an identity belong to the journal.
- **No other declarations** from DURABILITY.md L1: undo, doubt policy, reply mapping, freshness,
  authority, key lifetime. Each comes when something uses it.
- **No identity for reads,** and no way to say an identity is made from anything but whole
  arguments.

## DESIGN
- **`load` imports `asm_names.is_name`.** The rule is a pure function about words, shared so that
  load, assembler and disassembler agree on one rule; `asm_names` imports nothing.
- **Effect problems keep `function` -1,** and print as just their problem, as now.
- **The VM** copies the identity values when it builds a request: for position `p`, the argument
  at `p`. `load` has checked every position, so the copy can't go out of range.

## TESTS
- [ ] `test/load_test.la`: each new problem, and a program with all four kinds loading.
- [ ] `test/effects_test.la`: a request carries the kind and the identity's values in declared
      order, including an identity listed out of argument order (`identity 1 0`).
- [ ] `test/asm_effects_test.la`: each kind reads; `identity` with one and several positions; a
      missing kind; an unknown kind; `identity` with no positions; round trips with identities.
- [ ] Every existing test still passes with kinds added to its effects.

## ACCEPTANCE
- [ ] The objective's program assembles, loads and yields the request shown, in a test.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated where they change
- [ ] DECISIONS.md: a decision for kinds and identity, replacing decision 18's open naming limit.

## CALLS MADE IN DISCOVERY (for review)
- **Four kinds, splitting writes into `set` and `change`:** the study found the split decides how
  a bug is repaired (F38), and a host needs it as much as "can I retry".
- **The kind is required, with no default:** a default would let a program say nothing, which is
  what the study found goes wrong.
- **Identity is a list of argument positions:** the simplest form that expresses "one refund per
  order" or "one invoice per customer and month", with no expressions in declarations.
- **The request carries kind and identity values,** so a host can journal and key an effect from
  the request alone, as decision 17 already does with the name.
- **Effect names must be writable as text,** checked by `load`: this closes decision 18's gap
  instead of carrying it.
