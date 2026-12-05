# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

diesel is a Lua for Lugha: a register VM, host functions bound inline or yielding, runs saved as
values, a call log that rebuilds a run and moves it to changed code, and deadlines kept by the
host.

1. **Concurrency:** how a script waits on several host calls at once (an open decision).
2. **A limit on instructions between stops,** so a host can give a script a budget (an open
   decision).
3. **Functions as values:** calling a function chosen while running, and closures.
4. **Calls from the host into the script.**
5. **A front end** for a language that targets diesel, when one needs it.
