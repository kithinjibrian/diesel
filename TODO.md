# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

The thin slice that proves diesel's purpose (decision 15) is done. Next is the core: the rest of
what makes the durability guarantees complete, each tested in the simulator as it lands.

1. **Replies:** an effect's reply is done, not done or unknown; a refusal reaches the program as a
   value; an unknown reply is never taken as not done; each irreversible effect declares what
   happens when it is in doubt.
2. **Time:** the clock as an effect; durable timers and timeouts on waits; key lifetimes, so a
   retry past the other side's memory isn't sent; freshness checked by the runtime when it
   records an intent.
3. **One run, one host:** leases and fencing, so two hosts can't answer the same run; the
   simulator races two hosts.
4. **Repairing runs that diverge:** compensating effects for what a run already did, rehearsed
   and approved; the example host falls back to replay for a run file it can't read.

After the core: **records** as values, then **a front end** for a language that targets diesel,
and the experiment the research asked for: does it help agents write correct durable code?
