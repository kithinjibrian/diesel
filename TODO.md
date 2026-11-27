# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

The thin slice that proves diesel's purpose (decision 15) is done: effects yield, are declared,
journaled and replayed, runs are saved and moved, and a simulator checks it all under failure.

Next, to be decided together:

- **A front end** for a language that targets diesel, so programs aren't written in assembly.
- **Records** as values, so programs can describe an order or an email in one value.
- **Replies mapped to done, not done or unknown,** key lifetimes and a doubt policy per effect.
- **The example host falls back to replay** for a run file it can't read, as the simulator does.
- **Leases,** so two hosts can't answer the same run at once.
