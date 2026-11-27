# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

The thin slice that proves diesel's purpose (decision 15), in order:

1. **The example host keeps a journal:** a run file and a journal file, so a crash or a second
   answer can't repeat an effect.
2. **Replay:** a program run against its journal, each request compared with the one stored.
3. **A deterministic simulator:** a host that crashes and loses replies from a seed; the crash
   scenarios of THOUGHT_EXPERIMENTS.md as its tests.

After the slice: **a front end** for a language that targets diesel.
