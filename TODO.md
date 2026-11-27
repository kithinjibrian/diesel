# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

The thin slice that proves diesel's purpose (decision 15) is done. Next is the core: the rest of
what makes the durability guarantees complete, each tested in the simulator as it lands.

1. **Freshness:** using provenance, an effect declares how old the observations it rests on may
   be, and the journal refuses to send it on older ones, checked with the host's time when it
   records the intent.
2. **Untrusted text:** using provenance, answers from outside text are marked untrusted, and an
   effect that may not rest on them is refused.
3. **One run, one host:** leases and fencing, so two hosts can't answer the same run; the
   simulator races two hosts.
4. **Repairing runs that diverge:** compensating effects for what a run already did, rehearsed
   and approved; the example host falls back to replay for a run file it can't read.

After the core: **records** as values, then **a front end** for a language that targets diesel,
and the experiment the research asked for: does it help agents write correct durable code?
