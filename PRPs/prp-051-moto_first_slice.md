## FEATURE: Moto, diesel's first language: functions, `let`, `if`, calls and the operators, in indented blocks

## OBJECTIVE
`examples/sum.moto` runs from the command line:

```
# The sum of 1 to n, in constant space: the call in tail position loops.
fun sum(n, acc)
    if n == 0 then acc
    else sum(n - 1, acc + n)

fun describe(n)
    if n < 0 then "negative"
    else if n == 0 then "zero"
    else "positive"

fun double(x) = x * 2

fun main()
    let total = sum(100000, 0)
    print(total)
    print(describe(double(total)))
    print("done" ++ "!")
```

```
$ lughac run examples/run.la -- examples/sum.moto
5000050000
positive
done!
```

A mistake points at the source: `print(totl)` gives `sum.moto:15:11: totl isn't a parameter or
a let in scope`.

## CONTEXT
- **Read first:** decision 60 (the IR) and `docs/IR_GUIDE.md`; `src/ir/ir.la`; the assembly
  lexer (`src/asm/lexer.la`) and its errors (`src/asm/error.la`), whose shape this follows;
  `examples/run.la` and `src/runner.la`.
- **New:**
  - `src/moto/error.la`: `MotoError { line, column, problem: MotoProblem }`;
  - `src/moto/lexer.la`: text to tokens, with `Newline`, `Indent` and `Dedent`;
  - `src/moto/ast.la`: the syntax tree, each node with its position;
  - `src/moto/parser.la`: tokens to the tree;
  - `src/moto/build.la`: the tree to the IR, checking names and argument counts;
  - `src/moto/moto.la`: `compile(text) -> Result<Program, MotoError>`;
  - `test/moto_lexer_test.la`, `test/moto_parser_test.la`, `test/moto_run_test.la`;
  - `examples/sum.moto`; `docs/MOTO_GUIDE.md`.
- **Changed:** `src/lib.la` (re-exports `MotoError`, `MotoProblem`), `examples/run.la` (a
  `.moto` file is compiled, then run or disassembled as a `.dasm` one is),
  `test/examples_test.la`.
- **Principles:**
  - **Stages only depend backwards:** lexer → parser → build → `ir` → `program`. Nothing below
    imports `moto`.
  - **Never trust external input:** a malformed source file gives a `MotoError`, never a panic.
- **Decisions:** none open. A new decision records Moto's syntax and this slice.

## REQUIREMENTS

### Must Do
- **A file** is a list of `fun` definitions; `main` runs first and takes no parameters.
- **`fun name(a, b)`** then either `= expr` on the same line, or an indented block on the lines
  below.
- **A block** is lines at one indentation:
  - `let x = expr` binds `x` for the rest of the block (a later `let x` hides it);
  - `let x` with an indented block below binds the block's value;
  - any other line is an expression, run for its effect;
  - the last line is the block's value, and must not be a `let`.
- **`if c then a else b`:** each branch is an expression on the same line or an indented block
  below; `else` may start the next line, at the `if`'s indentation; `else if` chains. Without
  `else`, the value when `c` is false is `nil`.
- **Expressions:**
  - ints (`100_000`), `true`, `false`, `nil`, strings with `\n \t \" \\`;
  - names, calls `f(a, b)`, parentheses;
  - `+ - * / %`, unary `-`, `== != < <= > >=`, `++` (strings), `and`, `or`, `not`.
- **Precedence,** loosest first: `or`; `and`; `not`; comparisons (not chained: `a < b < c` is an
  error); `++`; `+ -`; `* / %`; unary `-`; calls. Binary operators group to the left.
- **`and` and `or` short-circuit,** and give the value that decided them, as Lua does.
- **`print(x)`** is built in: it prints `x` and gives `nil`.
- **Comments** run from `#` to the end of the line.
- **Indentation:** spaces only. A line deeper than the one before opens a block, and must follow
  a line that asks for one (ending in `then` or `else`, or a `fun` or `let` without `=`). A line
  that returns must return to an indentation already open. Inside brackets, lines go on with no
  regard to indentation.
- **`moto.compile(text)`** gives a `Program` that `load` accepts. Each `MotoError` holds a line
  and column, counted from 1, and reads as `line:column: problem`.
- **Errors (`MotoProblem`):**
  - from the text: an unexpected character, a tab, an unterminated string, an unknown escape, a
    number too big, an indentation that matches no open block, an indented line no line asked
    for;
  - from the grammar: `Expected(what, found)`; a block ending with a `let`; chained
    comparisons;
  - from names: no `main`, `main` taking parameters, two functions or two parameters sharing a
    name, a function named `print`, an unknown name, an unknown function, a function used as a
    value, a value called as a function, a call with the wrong number of arguments;
  - from lowering: `TooBig(text)` at the function's `fun`, for what the bytecode can't hold.
- **`examples/run.la`** picks by extension: `.moto` is compiled, `.dasm` assembled; both can be
  run, disassembled or given a budget.

### Must NOT Do
- **No closures, arrays, records, `match`, effects, `handle` or `host`:** each is a later PRP,
  in the order the guide's roadmap gives.
- **No string interpolation, no chaining syntax, no formatter for Moto.**
- **No assignment and no loops:** Moto is expressions only; a call in tail position loops.
- **No change to the VM, the IR or the assembler.**

## DESIGN
- **Lexer:** keeps a stack of open indentations. At a line's first token it compares the
  column with the top: deeper pushes and gives `Indent`; shallower pops, giving a `Dedent` for
  each, and must land on an open one. Blank and comment-only lines give nothing. Inside `(`
  brackets no `Newline`, `Indent` or `Dedent` is given. At the end it closes every open block.
  Whether a line may open a block is the parser's business: an `Indent` it didn't ask for is an
  error there.
- **Tree:** `Fun { name, params, body, line, column }`; expressions carry their position so the
  builder can point at a name.
- **Builder:** a block becomes nested `Let`s and `Seq`s; `a and b` becomes
  `Let(tmp, a, If(tmp, b, tmp))` with a name the source can't spell; `print` becomes the
  `Print` primitive. Names are checked here, with positions, so `LowerError`s for names never
  happen; lowering's remaining errors become `TooBig` at the function's `fun`.

## TESTS
- [ ] `test/moto_lexer_test.la`: tokens of each kind; indents and dedents, several at once;
  brackets across lines; comments and blank lines; each lexer error with its position.
- [ ] `test/moto_parser_test.la`: precedence and grouping; `if` inline, as blocks, with
  `else` on the next line, with `else if`, without `else`; `let` inline and as a block; one-line
  and block `fun`; each grammar error.
- [ ] `test/moto_run_test.la`: the objective; `and`/`or` short-circuiting and their values;
  `let` hiding; each name error with its position; the error sentence format.
- [ ] `test/examples_test.la`: `examples/sum.moto` prints its three lines.

## ACCEPTANCE
- [ ] `lughac run examples/run.la -- examples/sum.moto` prints the objective's output;
  `--disassemble` shows the lowered program.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [ ] Every `public` item documented; `docs/MOTO_GUIDE.md` covers the slice and the roadmap;
  CHANGELOG, TODO, DECISIONS and CLAUDE.md updated.

## CALLS MADE IN DISCOVERY (for review)
By the user: the name **Moto** and `.moto`; `fun`, not `fn`; `=` only before a body on the same
line; no `|>` and no chaining syntax for now; no structs or classes (records, when they come,
are plain values).

Mine:
- **`then` and `else` as words,** with the branch on the same line or in a block below; the
  same `then` will start `match` and `handle` arms later.
- **`if` without `else` gives `nil`,** so a block can run something only when a condition holds,
  as `if debug then print(x)`.
- **No line continuation by indentation:** a deeper line always opens a block, and long
  expressions break inside brackets, as in Python. One rule for the lexer and the formatter.
- **`and`/`or` give the deciding value** (Lua's rule), since diesel's truth already follows
  Lua's: only `false` and `nil` are false.
- **Comparisons don't chain:** `a < b < c` means nothing useful with these values, so it is an
  error instead of a surprise.
- **`++` joins strings,** leaving `+` for numbers only.
- **The front end checks names itself,** so each error points at the source; lowering's name
  errors can't happen from Moto.
- **`src/moto/`, its own folder,** split by stage as the assembler is.
