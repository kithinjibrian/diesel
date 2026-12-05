# The diesel IR — a guide for front ends

A front end turns its language into the IR, a tree of Lugha values, and `lower.lower` turns the
tree into a diesel program. The front end never thinks about registers, jumps or instruction
encoding: it says what the program means, and lowering decides how it runs.

```lugha
import diesel { Expr, Fn, Module, PrimOp, Bindings, Vm };
import diesel.ir.lower;
import diesel.program.load;

let main = Fn { name: "main", params: [], body:
    Expr.Prim(PrimOp.Print, [Expr.Prim(PrimOp.Add, [Expr.Int(2), Expr.Int(3)])]) };
let program = lower.lower(Module { functions: [main] })?;     // a LowerError if it can't
let mut vm = Vm.new(load.load(program)?, Bindings.new())?;
vm.run()?;                                                     // vm.output() is ["5"]
```

## The tree

A `Module` is a list of `Fn`s; the one named `main` runs first and takes nothing. An `Fn` has a
name, its parameters' names, and a body: one `Expr`, whose value the call gives.

Every node is an expression with a value, so one IR serves a language of expressions and a
language of statements alike: a statement is an expression whose value is `nil`.

| Node | Value |
| --- | --- |
| `Int(n)`, `Bool(b)`, `Str(s)`, `Nil` | itself |
| `Var(name)` | a parameter's or a `Let`'s value, the innermost in scope |
| `Let(name, value, body)` | `body`'s, with `name` bound to `value` in `body` only |
| `Prim(op, args)` | the primitive's result (below) |
| `Call(name, args)` | what the module's function `name` returns |
| `If(cond, then, else)` | `then`'s when `cond` counts as true, else `else`'s |
| `Set(name, value)` | `nil`; assigns a parameter or a `Let`'s name in scope |
| `Seq(exprs)` | the last one's, after running each in order; `nil` when empty |
| `While(cond, body)` | `nil`; runs `body` while `cond` counts as true |
| `Break`, `Continue` | leave, or start again from its condition, the nearest `While` |
| `Return(value)` | leaves the function with `value` |

Only `false`, `nil` and errors count as false; `0` and `""` count as true.

**Primitives** (`PrimOp`): `Add Sub Mul Div Mod` on ints; `Neg`; `Eq Ne` on any values (different
kinds are never equal); `Lt Le Gt Ge` on ints; `Not`; `Concat` on strings; `Print`, which writes
its argument's text as a line and has the value `nil`. Each takes two arguments, except `Neg`,
`Not` and `Print`, which take one.

## What lowering promises

- **Left to right:** every argument is evaluated in order, before what takes it.
- **Tail calls are found for you.** A `Call` in tail position replaces the caller's frame
  (`TCALL`), so recursion in tail position never meets the frame limit. Tail positions: a
  function's body; a `Let`'s body; a `Seq`'s last expression; both branches of an `If` in tail
  position; and `Return`'s value, wherever the `Return` is.
- **Structured control only:** there is no `goto`. Every jump is a `While`, `Break`, `Continue`,
  `Return` or `If`, so lowering knows where each one lands.
- **Untyped:** a typed language checks its types before it builds the IR.

## Writing a front end

- **A functional language** uses `Let`, `If`, `Call` and recursion, and never needs `Set` or
  `While`: write the call in tail position and it loops.
- **A statement language** writes a block as a `Seq`, `x = e` as `Set`, loops as `While`, and
  `return` as `Return`. `return f(x)` is a tail call too.
- **Sequencing for effect** in an expression language is a `Seq`, or `Let("_", e, rest)`.
- **`&&` and `||`** are `If`s: `a && b` is `If(a, b, Bool(false))`.

## Errors

A tree lowering can't take gives a `LowerError` naming the function it is in: no `main`, or
`main` taking parameters; two functions or two parameters sharing a name; an unknown variable
or function; a call or primitive given the wrong number of arguments; a `Break` or `Continue`
outside any `While`; more than 256 values live at once; or more functions, constants, or a
longer jump than the bytecode can name.

## Not yet

Closures, records and arrays, `match`, effects and handlers, and host calls: each comes when a
language needs it. There is no text form of the IR yet; `disassembler.disassemble` shows what
lowering made.
