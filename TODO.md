# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

diesel is a Lua for Lugha and its laboratory: a register VM, host operations bound inline or
yielding, effect handlers with continuations as values, runs saved as values, a call log that
rebuilds a run and moves it to changed code, and deadlines kept by the host.

1. **Waiting on several host calls at once:** async host operations in the host library (an open
   decision), with a fiber scheduler built from handlers as the example.
2. **A limit on instructions between stops,** so a host can give a script a budget (an open
   decision).
3. **Functions as values:** calling a function chosen while running, and closures.
4. **Calls from the host into the script.**
5. **A front end** for a language that targets diesel, when one needs it.
