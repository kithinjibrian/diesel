## FEATURE: Records and arrays in the IR, as the plain values the VM already has, for any front end

## OBJECTIVE
A front end can build, read and change records and arrays. The IR gives the values decision 37
made, and each language keeps its own rules on top. The same list of totals, built as a
functional language would and as a C-like one would:

```lugha
// fun totals(xs, i, acc) = if i == len(xs) then acc
//                          else totals(xs, i + 1, acc ++ [xs[i].amount])
let functional = Fn { name: "totals", params: ["xs", "i", "acc"], body:
    Expr.If(prim(Op.Eq, [var("i"), prim(Op.Len, [var("xs")])]),
        var("acc"),
        Expr.Call("totals", [var("xs"), prim(Op.Add, [var("i"), Expr.Int(1)]),
            prim(Op.Append, [var("acc"),
                prim(Op.Field, [prim(Op.Index, [var("xs"), var("i")]), Expr.Str("amount")])])])) };

// totals(xs) { acc = []; i = 0; while (i < len(xs)) { acc.push(xs[i].amount); i = i + 1; } return acc; }
let looping = Fn { name: "totals", params: ["xs"], body:
    Expr.Let("acc", Expr.Arr([]), Expr.Let("i", Expr.Int(0), Expr.Seq([
        Expr.While(prim(Op.Lt, [var("i"), prim(Op.Len, [var("xs")])]), Expr.Seq([
            Expr.Set("acc", prim(Op.Append, [var("acc"),
                prim(Op.Field, [prim(Op.Index, [var("xs"), var("i")]), Expr.Str("amount")])])),
            Expr.Set("i", prim(Op.Add, [var("i"), Expr.Int(1)])),
        ])),
        Expr.Return(var("acc")),
    ]))) };

// main: print(totals([{amount: 5, by: "juma"}, {amount: 7, by: "amina"}], ...))
// both print [5, 7]; the record passed in is unchanged
```

## CONTEXT
- **Read first:** decision 37 (records and arrays are values, immutable, records found by name),
  decision 60 (the IR), `docs/IR_GUIDE.md`; `src/ir/ir.la`, `src/ir/lower.la` (`primitive`,
  `operand`, how `Set` lowers into the variable's own register), `src/vm/compound.la` (what
  each instruction reads and writes).
- **New:** `src/ir/compound.la` (lowering the literals and the record and array primitives, so
  `lower.la`, at 414 lines, stays under 500); `test/ir_compound_test.la`.
- **Changed:** `src/ir/ir.la` (`Arr`, `Rec`, `Member`, seven `PrimOp`s, `arity` up to 3),
  `src/ir/lower.la` (dispatch to `compound`, `sets` sees the new nodes, `LowerError.TwoMembers`
  and `TooBig` for a literal), `src/lib.la` (re-exports `Member`), `docs/IR_GUIDE.md` (the new
  nodes, and what a language adds to keep its own rules), TODO (records and arrays come before
  closures).
- **Principles:**
  - **The VM is shaped by what languages need, not by one language:** the IR gives the
    primitives decision 37 made, named for what they do; neither Moto nor any host's needs
    decide their shape. A language with stricter rules adds them in its front end.
  - **Prefer the more expressive primitive:** a field's name is an expression, as the VM reads
    it from a register; a constant name costs one constant.
  - **Errors are values:** a tree lowering can't take is a `LowerError`; a wrong value at run
    time is the VM's fault, as today.
- **Decisions:** none open. 37 and 60 are followed as they stand.

## REQUIREMENTS

### Must Do
- **Literals:**
  - `Expr.Arr(Expr[])`: an array of the values, evaluated left to right.
  - `Expr.Rec(Member[])`, with `public struct Member { public name: string, public value: Expr }`:
    a record of the members, their values evaluated left to right in the order written. Names
    are fixed in the tree, so a name given twice is `LowerError.TwoMembers(fn, name)`.
  - A literal with more than 65 536 elements or 1 024 members is `LowerError.TooBig`.
- **Primitives** (`PrimOp`), each a VM instruction; none changes the value it is given:

  | PrimOp | Args | Value | Instruction |
  | --- | --- | --- | --- |
  | `Len` | 1 | a string's characters, an array's elements, a record's fields | `LEN` |
  | `Index` | 2 | array's element at an int, counted from 0 | `GETI` |
  | `Append` | 2 | a new array: the array with the value after its last | `APPEND` |
  | `SetIndex` | 3 | a new array: the element at the int replaced by the value | `SETI` |
  | `Field` | 2 | the record's field named by the string | `GETF` |
  | `HasField` | 2 | whether the record has a field named by the string | `HASF` |
  | `SetField` | 3 | a new record: the field named by the string set to the value, added if new | `SETF` |

- **`arity`** gives 1, 2 or 3; `PrimArity` is unchanged.
- **`Eq`, `Ne`, `Print`** take records and arrays as they already do in the VM; the guide says so.
- **A change to a variable reuses its register:** `Set(x, Prim(Append | SetIndex | SetField,
  [Var x, …]))` lowers to the instruction on `x`'s own register, with no copy, so appending to
  a variable in a loop grows the array in place.
- **No operand is overwritten before it is read,** whatever registers the target and the
  operands share.
- **The guide** gains the new nodes and a section on what a language does to keep its own rules
  (below).

### Must NOT Do
- **No new VM instruction or fault:** removing a field, a record's names, slicing, joining two
  arrays and maps wait for a language that needs them, as VM PRPs.
- **No checks lowering can't make:** an index out of range, a missing field or a value of the
  wrong kind faults in the VM (`OutOfRange`, `NoField`, `NotAnArray` and the rest), as an
  assembly program does.
- **No references or shared mutable values:** the IR's values are the VM's, and the VM has none.
- **No optimisation beyond reusing a variable's register:** decision 60 rules it out. Building
  an array by passing it to a tail call still copies it at each step (below).
- **No closures, `match`, effects or host calls.**

## DESIGN
- **Literals:** `NEWARR` or `NEWREC` in a register, then each value into the next free register
  and `APPEND`, or the name's constant into one and `SETF`. Built in `t` when no variable in
  scope lives in `t`, else in a new register and moved to `t`, so `Set(p, Rec([x: Var p]))`
  reads `p` before it is replaced.
- **`Append`, `SetIndex`, `SetField`:** the operands are lowered as `operand` lowers them today.
  The instruction changes its first register, so:
  - the first operand is already in `t` (the reuse above): the instruction runs on `t`;
  - otherwise, if no later operand lives in `t`: `MOVE t, first`, then the instruction on `t`;
  - otherwise: `MOVE` the first into a new register, the instruction there, then `MOVE` it to
    `t`.
- **`Len`, `Index`, `Field`, `HasField`:** one instruction into `t`, as the other primitives.
- **Names:** `Member`, not `Field`, which `vm.value` already names and `lib.la` re-exports.

### What a language adds to keep its own rules (for the guide)
| Rule | What its front end does |
| --- | --- |
| A missing index gives `nil` (Lua) | an `If` on `Len` around `Index` |
| Indexes start at 1 (Lua) | subtracts 1 |
| `a[-1]` is the last (Python) | adds `Len` when the index is negative |
| A record's shape is fixed (typed languages) | checks before building the IR; `NoField` remains as a backstop |
| `x.f = v`, `a[i] = v` (statement languages) | `Set(x, SetField(Var x, …))`, `Set(a, SetIndex(Var a, …))` |
| Records are plain values (Moto) | nothing: never emits `Set` |
| Objects are shared and changed through any holder (JS, Python) | can't be expressed: no references |

### The cost left
A value passed to a call stays in the caller's register too, so `Append` on it copies the array:
building a list by tail recursion, as the functional objective does, costs time that grows with
the square of its length. Moving a variable's value at its last use would end that; it is an
optimisation, which decision 60 rules out for now.

## TESTS
- [x] `test/ir_compound_test.la`:
  - `Arr` and `Rec` literals: empty, nested, values evaluated left to right; `Rec` members in
    any order equal to the same record; `Print` of each;
  - each primitive's value; `SetIndex`, `Append` and `SetField` leave the value given unchanged
    (the old value printed after);
  - field names from an expression (a `Concat`), not only `Str`;
  - `Eq` and `Ne` on records and arrays;
  - both forms of the objective print `[5, 7]`;
  - the disassembly of `Set(acc, Append(Var acc, …))`: `APPEND` on `acc`'s register, no `MOVE`;
  - the target shared with an operand: `Set(v, Append(Var xs, Var v))`,
    `Set(p, Rec([x: Var p]))`, `Set(p, SetField(Var q, Str "x", Var p))` each read the old value;
  - faults from running: `Index` out of range, `Field` missing, `Field` of an array;
  - `LowerError`: `TwoMembers`; `PrimArity` for a 3-argument primitive given 2; `TooBig` for a
    literal over the limit; each error's text.

## ACCEPTANCE
- [x] Both forms of the objective print `[5, 7]`.
- [x] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [x] Every `public` item documented; `docs/IR_GUIDE.md` covers the new nodes and what a
  language adds; CHANGELOG, TODO and DECISIONS (decision 61) updated.

## CALLS MADE IN DISCOVERY (for review)
- **Before closures,** by the user's choice: TODO had closures first; a host needs records and
  arrays now, and nothing in them depends on closures.
- **Neither Moto nor a host shapes the IR,** by the user's choice: the primitives are decision
  37's, and a language with stricter rules keeps them in its own front end (the table above).
- **Values, not places:** a change gives a new value, as the VM does; a statement language
  writes `x.f = v` as `Set` of the changed value. This serves Moto's plain values and C-like
  assignment alike, and keeps the call log's values fixed.
- **Field names are expressions** in the primitives and fixed strings in a `Rec` literal: the
  literal's names are checked for duplicates at lowering, and a record with computed names is
  built with `SetField`.
- **`Rec` and `Arr` as nodes, not primitives:** they take any number of values, which `PrimOp`'s
  fixed arity can't say.
- **`Member`** for a literal's entry, since `Field` is taken.
- **Reusing a variable's register for its own change** is not a new optimisation: lowering
  already reads a variable from its own register and `Set` already lowers into it; this keeps
  that from being undone by a copy.
- **The literal limits are checked at lowering,** where they are known, not left to fault.
- **Git:** this work goes on the branch `prp-052-ir_records_arrays`.

## CHANGES MADE WHILE BUILDING (for review)
- **A record literal's name is loaded into its own register for each member,** after the
  value, so a member's value may come from a variable's own register without a copy.
- **A fuzz run in the scratchpad** lowered 60 000 random trees of literals, changes and `Set`s
  over three variables and compared each run's output, and whether it faulted, with a direct
  interpreter of the tree: no difference.
- **Decision 61.**
