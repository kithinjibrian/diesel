# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

diesel is a Lua for Lugha and its laboratory: a register VM, host operations bound inline or
yielding, effect handlers with continuations as values, runs saved as values, a call log that
rebuilds a run and moves it to changed code, deadlines kept by the host, host calls started and
collected in whatever order they finish, budgets of instructions, functions as values with
closures, calls from the host into a script's functions, and callbacks.

1. **Reentrant calls:** an inline host function calling back into the running VM (an open
   decision).
2. **A front end** for a language that targets diesel, when one needs it.
