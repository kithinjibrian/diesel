# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

diesel is a Lua for Lugha and its laboratory: a register VM, host operations bound inline or
yielding, effect handlers with continuations as values, runs saved as values, a call log that
rebuilds a run and moves it to changed code, deadlines kept by the host, host calls started and
collected in whatever order they finish, and budgets of instructions.

1. **Deadlines on started host calls.**
2. **Functions as values:** calling a function chosen while running, and closures.
3. **Calls from the host into the script.**
4. **A front end** for a language that targets diesel, when one needs it.
