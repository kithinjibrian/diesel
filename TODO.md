# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

The thin slice that proves diesel's purpose (decision 15) is done. Next is the core: the rest of
what makes the durability guarantees complete, each tested in the simulator as it lands.

1. **Compensations:** for a run whose divergent past did something (a refund, a set, an email),
   a declared compensating effect, rehearsed and approved, so it can be repaired too; the example
   host falls back to replay for a run file it can't read.

Smaller, when needed: races in the simulator; a store backed by a real database (a new `Store`,
nothing else).

After the core: **records** as values, then **a front end** for a language that targets diesel,
and the experiment the research asked for: does it help agents write correct durable code?
