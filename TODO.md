# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

diesel is a Lua for Lugha and its laboratory: a register VM, host operations bound inline or
yielding, effect handlers with continuations as values, runs saved as values, a call log that
rebuilds a run and moves it to changed code, deadlines kept by the host, host calls started and
collected in whatever order they finish, budgets of instructions, functions as values with
closures, calls from the host into a script's functions, callbacks, host functions that call
the script back, tail calls, and an IR that front ends lower to bytecode.

1. **The first language:** indentation blocks, `fn` for functions and `let` for values,
   parenthesised calls, pipelines, word keywords; expressions only, with tail calls and effect
   handlers. It lexes, parses and builds IR.
2. **The IR grows with it,** one feature per PRP: closures, `match`, effects and handlers,
   host calls. Records and arrays came first, because a host needed them before the language.
