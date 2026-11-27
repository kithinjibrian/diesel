# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

The thin slice that proves diesel's purpose (decision 15) is done. Next is the core: the rest of
what makes the durability guarantees complete, each tested in the simulator as it lands.

1. **One run, one host:** leases and fencing, so two hosts can't answer the same run; the
   simulator races two hosts.
2. **Repairing runs that diverge:** compensating effects for what a run already did, rehearsed
   and approved; the example host falls back to replay for a run file it can't read.

After the core: **records** as values, then **a front end** for a language that targets diesel,
and the experiment the research asked for: does it help agents write correct durable code?
