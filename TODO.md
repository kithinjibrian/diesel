# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

The thin slice that proves diesel's purpose (decision 15), in order:

1. **Effect declarations:** each effect's kind and identity, checked on load.
2. **Saving a run:** a `Vm` to bytes and back, checked on load.
3. **A journal in a host library:** intents, results, keys from the run and the sequence number,
   stored requests.
4. **Replay:** a program run against its journal, each request compared with the one stored.
5. **A deterministic simulator:** a host that crashes and loses replies from a seed; the crash
   scenarios of THOUGHT_EXPERIMENTS.md as its tests.

After the slice: **a front end** for a language that targets diesel.
