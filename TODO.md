# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

diesel is a Lua for Lugha and its laboratory: a register VM, host operations bound inline or
yielding, effect handlers with continuations as values, runs saved as values, a call log that
rebuilds a run and moves it to changed code, deadlines kept by the host, and host calls started
and collected in whatever order they finish.

1. **A limit on instructions between stops,** so a host can give a script a budget (an open
   decision).
2. **Deadlines on started host calls.**
3. **Functions as values:** calling a function chosen while running, and closures.
4. **Calls from the host into the script.**
5. **A front end** for a language that targets diesel, when one needs it.
