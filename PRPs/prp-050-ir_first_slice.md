## FEATURE: An IR that front ends build and diesel lowers to bytecode, for expression and statement languages alike

## OBJECTIVE
The same sum, written as a functional language and as a C-like one would build it, lowers to a
program that runs:

```lugha
// fn sum(n, acc) = if n == 0 then acc else sum(n - 1, acc + n)
let recursive = Fn { name: "sum", params: ["n", "acc"], body:
    Expr.If(prim(Op.Eq, [var("n"), Expr.Int(0)]),
        var("acc"),
        Expr.Call("sum", [prim(Op.Sub, [var("n"), Expr.Int(1)]),
                          prim(Op.Add, [var("acc"), var("n")])])) };

// int sum(int n) { int acc = 0; while (n > 0) { acc = acc + n; n = n - 1; } return acc; }
let looping = Fn { name: "sum", params: ["n"], body:
    Expr.Let("acc", Expr.Int(0), Expr.Seq([
        Expr.While(prim(Op.Gt, [var("n"), Expr.Int(0)]), Expr.Seq([
            Expr.Set("acc", prim(Op.Add, [var("acc"), var("n")])),
            Expr.Set("n", prim(Op.Sub, [var("n"), Expr.Int(1)])),
        ])),
        Expr.Return(var("acc")),
    ])) };

let p = lower.lower(Module { functions: [main_printing_sum_of(100000), recursive] })?;
// runs and prints 5000050000; the recursive call lowers to TCALL, so no frame limit
```

## CONTEXT
- **Read first:** decisions 55 (function values) and 59 (tail calls); `src/program/program.la`,
  `src/program/instr.la`, `src/program/load.la`; the assembler, for how names and constants
  become a `Program`.
- **New:** `src/ir/ir.la` (the tree), `src/ir/lower.la` (the tree to a `Program`);
  `test/ir_expressions_test.la`, `test/ir_statements_test.la`.
- **Changed:** `src/lib.la` (re-exports the IR's types), `docs/DASM_GUIDE.md` (a short IR
  section, or a new `docs/IR_GUIDE.md`).
- **Principles:**
  - **Stages only depend backwards:** `ir` imports `program` and `vm/value`; the VM never
    imports `ir`.
  - **Errors are values:** a tree lowering can't take gives a `LowerError`, never a panic.
- **Decisions:** none open. The language's own syntax (indentation, `fn` and `let`) is for its
  own PRP; nothing here depends on it.

## REQUIREMENTS

### Must Do
- **The tree:**
  - `Module { functions: Fn[] }`, run from `main`;
  - `Fn { name, params: string[], body: Expr }`;
  - `Expr`:
    - values: `Int`, `Bool`, `Str`, `Nil`, `Var(name)`;
    - `Let(name, value, body)`: binds `name` in `body` only; an inner `Let` may hide an outer
      name;
    - `Prim(Op, args)`: `Add Sub Mul Div Mod Neg Eq Ne Lt Le Gt Ge Not Concat Print`;
    - `Call(name, args)`: a function of the module;
    - `If(cond, then, else)`: an expression, its value the branch taken's;
    - `Set(name, value)`: assigns a variable in scope (a `Let` or a parameter); its value is
      `nil`;
    - `Seq(exprs)`: runs each in order; its value is the last one's, `nil` when empty;
    - `While(cond, body)`: loops while `cond` counts as true; its value is `nil`;
    - `Break`, `Continue`: leave, or start again, the nearest `While`;
    - `Return(value)`: leaves the function with `value`.
- **Evaluation order:** left to right, every argument before the call or primitive.
- **Tail calls are found:** a `Call` in tail position lowers to `TCALL`. Tail positions are a
  function's body, a `Let`'s body, a `Seq`'s last expression, both branches of an `If` in tail
  position, and `Return`'s value.
- **`lower.lower(m) -> Result<Program, LowerError>`:** a `Program` that `load` accepts, its
  functions named as the module names them, `main` the entry.
- **`LowerError`,** naming the function it is in:
  - `NoMain`; `MainTakesParams`;
  - `TwoFunctions(name)`; `TwoParams(fn, name)`;
  - `UnknownVariable(fn, name)` (also for `Set`); `UnknownFunction(fn, name)`;
  - `Arity(fn, callee, takes, given)`; `PrimArity(fn, op, given)`;
  - `OutsideLoop(fn, what)` for a `Break` or `Continue` outside any `While`;
  - `TooManyRegisters(fn)` when more than 256 values would be live at once;
  - `TooBig(what)` for more functions, constants or a longer jump than the bytecode can name.

### Must NOT Do
- **No closures, records, arrays, `match`, effects, handlers or host calls:** each is a later
  PRP, when the language needs it.
- **No optimisation** beyond tail calls and not copying a value already where it belongs.
- **No IR text format and no front end.**

## DESIGN
- **Registers as a stack:** parameters take `r0` onwards; each `Let` and each temporary takes the
  next free register and gives it back when its scope ends. A function's register count is the
  most ever in use.
- **`lower(e, target)`** writes `e`'s value into register `target`. A call's arguments go into
  the next free registers in a row, as `CALL` reads them; its result lands in the first, then
  moves to `target` if that is another register.
- **Control:** `If` and `While` lower to `JMPF` and `JMP`, their distances filled in once the
  code they skip is known. A `While` keeps where its test starts and a list of `Break` jumps to
  patch at its end. A non-tail `Return(e)` lowers `e` into a register and `RET`s it.
- **Comparisons:** `Gt` and `Ge` are `LT` and `LE` with their registers swapped, after both
  sides are evaluated in order; `Ne` is `EQ` then `NOT`.
- **Constants:** integers and strings go in the constant section once each; `true`, `false` and
  `nil` use `LOADBOOL` and `LOADNIL`.

## TESTS
- [x] `test/ir_expressions_test.la`:
  - each value, `Let` (and hiding), each `Prim`, `Call`, and nested calls evaluated in order;
  - `If` as a value and in tail position; the recursive sum at 100 000, past the frame limit;
  - a disassembled function, to show registers in a row and `TCALL` where expected;
  - each `LowerError` except the loop ones, and `TooManyRegisters`.
- [x] `test/ir_statements_test.la`:
  - `Set` of a parameter and of a `Let`; `Seq`'s value;
  - `While` with `Break` and `Continue`; nested loops, each `Break` leaving its own;
  - `Return` from inside a loop and from a branch; `return f(x)` lowers to `TCALL`;
  - the C-like sum; `OutsideLoop` for `Break` and `Continue`; `Set` of an unknown name.

## ACCEPTANCE
- [x] Both forms of the objective print 5000050000.
- [x] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [x] Every `public` item documented; CHANGELOG, TODO and DECISIONS updated; the IR documented
  for someone writing a front end.

## CALLS MADE IN DISCOVERY (for review)
- **Both styles in the first slice,** by the user's choice: `Set`, `Seq`, `While`, `Break`,
  `Continue` and `Return` decide the shape of lowering (jump targets, where a return lands), so
  they come now.
- **A nested expression tree,** not A-normal form, continuation-passing style or a control-flow
  graph: front ends stay simple, tail calls are found from the tree's shape, and lowering is one
  pass. An A-normal pass can go inside lowering later, if diesel ever optimises.
- **Structured control flow only** (`While`, `Break`, `Continue`, `Return`; no `goto`), as
  WebAssembly does: every jump target is known from the tree.
- **Untyped:** diesel's values carry their kinds; a typed language checks before it builds IR.
- **`Gt`, `Ge` and `Ne` in the IR,** though diesel has no such instructions, so no front end
  swaps operands itself.
- **No printer or text form yet:** the disassembler shows what lowering made, which is what
  tests need.
- **`src/ir/`** as a folder of its own, beside the other stages, re-exported from `lib.la`.

## CHANGES MADE WHILE BUILDING (for review)
- **`PrimOp`, not `Op`,** for the primitives' enum: the package already re-exports `Op` (a
  program's operations).
- **`lower.la` split,** by the user's choice: the lowering state and its tools (registers,
  instructions, jumps, names in scope, constants) moved to `src/ir/lowering.la` (131 lines);
  `lower.la` keeps `lower`, `LowerError` and the tree walk (414 lines). The two import each
  other, which Lugha allows.
- **The IR is documented in a new `docs/IR_GUIDE.md`,** not in the assembly guide.
- **A function needing no registers declares none** (`main 0 0` for a `main` returning `nil`).
- **A variable is read from its own register** when nothing evaluated after it in the same
  primitive can assign it; otherwise it is copied first, so `Set` inside a later argument can't
  change an earlier one.
- **Multiline strings** (`"""`) for the expected disassembly in the new tests; the older tests
  still build text from line lists.
- **Decision 60.**
