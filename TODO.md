# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

diesel is a Lua for Lugha and its laboratory: a register VM, host operations bound inline or
yielding, effect handlers with continuations as values, runs saved as values, a call log that
rebuilds a run and moves it to changed code, and deadlines kept by the host.

1. **Saving continuations:** a run holding one can be saved and restored, every frame inside it
   checked on restore.
2. **Concurrency:** how a script waits on several host calls at once, and uses several cores (an
   open decision, narrowed by handlers).
3. **A limit on instructions between stops,** so a host can give a script a budget (an open
   decision).
4. **Functions as values:** calling a function chosen while running, and closures.
5. **Calls from the host into the script.**
6. **A front end** for a language that targets diesel, when one needs it.
