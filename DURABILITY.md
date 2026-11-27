# Durability

What it takes, from the language down to the machine that runs it, for a program to be durable, when most of the programs are written by agents.

This is a study of the problem, not a design for any particular system. It defines a durable program, lists the problems that stand in the way, and says what each layer of a language's stack can and can't do about each one. Short citations like (Helland 2012) point to the Sources at the end. Findings marked F1–F50 come from the scenarios walked in THOUGHT_EXPERIMENTS.md, which shows the failure behind each one.

---

## 1. What a durable program is

A **durable program** is one whose run, seen from outside, looks as if it happened once, without interruption, even though crashes, restarts, long waits and deploys happened along the way.

This can be made precise: define what a fault-free run of the program does, and require that every run with failures and recoveries is equivalent to one. Durable Functions proves exactly this for its replay engine, on the condition that the code between steps is deterministic (Burckhardt 2021).

That splits into guarantees. Each one is something you could check.

| | Guarantee | Means |
|---|---|---|
| **G1** | **Progress** | Finished work is never lost. A crash costs only the work done since the last saved point. |
| **G2** | **Effects** | Each action on the outside world happens exactly once if the other side can recognise a repeat, and at most once otherwise, and then a doubt is reported, never hidden. "Exactly once" is never a property of delivery: it is delivery at least once plus a receiver that ignores repeats, in both directions (Helland 2012). |
| **G3** | **Consistency** | After recovery the program carries on with the same values and makes the same choices it would have made had nothing happened. |
| **G4** | **Waiting** | A wait of any length (a timer, a reply, a person) holds no running process and survives anything that happens meanwhile. |
| **G5** | **Evolution** | Code and data formats can change while runs are in flight, and every run's behaviour stays defined. |
| **G6** | **Visibility** | At any moment someone can see where a run is, what it holds, what it has done to the world and why it stopped, in values that say what they mean. |
| **G7** | **Integrity** | Saved state is exactly what the program saved: not tampered with, not leaked, and not resumed twice or run by two workers at once. |

One more property isn't durability, but durability creates the need for it, so it's listed too:

| | | |
|---|---|---|
| **G8** | **Freshness** | An action is taken on facts recent enough to justify it. Durability stretches a run over days, so facts age while the program waits. |

A problem that breaks none of these is not a durability problem. A guarantee no problem touches would be padding.

---

## 2. The setting: agents, twice

Agents show up in two roles, and each makes durability harder.

**Agents as the workload.** An agent that refunds a customer, orders stock or chases an invoice:
- runs for days and waits on people and other systems;
- calls a model whose answers differ every time;
- reads text from outside (emails, web pages, tickets) that can contain instructions;
- acts on systems that move money or send messages, where a repeat or a miss is costly.

**Agents as the author.** More and more of this code is written by coding agents, and that changes which mistakes matter:
- **Agents learn the documented rules and break the undocumented ones.** Three coding agents each built the refund agent below on a durable engine, from a plain task description (THOUGHT_EXPERIMENTS.md, method 4). None read the clock or randomness in workflow code; all put every outside call in a step, recorded the model's answer and used idempotency keys. Yet all three could refund twice. Each scoped its keys wrongly (one too broad, two too narrow), none treated an operator's reset or restart as something that re-runs effects, and two misread a remote answer that meant "this may have happened". Agents have learned the **syntactic** rules of determinism, which engines document. They haven't learned the **semantic** rules of effect identity (what a key covers, what counts as the same effect, what a reply means), which no engine states as rules.
- **Tests don't exercise the failure.** Ordinary tests rarely crash mid-run, lose a reply or deploy during a wait, so these bugs pass review and appear weeks later in production. None of the three agents' tests crashed, reset or raced anything, and their comments claimed properties the code didn't have ("a reset can't refund twice"). A 2026 conformance harness found five agent frameworks breaking basic resume guarantees, for example re-running completed steps that had effects (Khan 2026, preprint).
- **Agents write what they've seen most.** Their training data is full of `now()`, `random()`, unkeyed HTTP calls and in-memory state, which are exactly the habits that break durability.
- **Agents repair code too.** When a run gets stuck, the agent asked to fix it needs to see the run's state, not guess from logs. Repair is also where an agent can do the most quiet damage (section 7).

The consequence for the whole stack: **every rule a durable program must follow has to be checked by a machine, or made impossible to break**, above all the rules about what an effect is. A rule that lives only in documentation may be learned; a rule that lives nowhere will be broken.

---

## 3. The problems

Each problem gives an example, the guarantee it breaks, and why it's hard. P1–P23 were reasoned out first; P24–P33 were found by testing the list against 23 real incidents and three agent-written programs (THOUGHT_EXPERIMENTS.md, methods 2 and 4); P34–P37 by walking three very different programs: an account steward that runs for years, a migration of a million records, and a coding agent (method 3); P38–P44 by a review for blind spots, walked the same way. For six problems (P7, P10, P12, P18, P21, P22) no public incident has been found yet: they're well reasoned, but the evidence for them is still argument. The examples use one task throughout:

> **The refund agent.** A customer emails asking for a refund. The agent reads the order, asks a model whether the request qualifies, refunds up to $50 on its own, asks a manager above that and waits up to three days for an answer, then refunds and emails the customer.

### Losing and repeating work

**P1. A crash loses the run.**
The process dies after the model call and before the refund. If the run's state lived only in memory, it's gone.
*Breaks:* G1. *Hard because:* something must decide what to save and when, and saving after every instruction is too slow. Saving less often leaves a window in which code, and any effects in it, runs again (Kappa admits this for code between its checkpoints; Zhang 2020).

**P2. Recovery takes a different path.**
Some engines recover by re-running the code from the top and handing back logged answers for the steps already done. If the code read the clock, drew a random number, iterated an unordered map, or let two threads race, the second run can choose differently from the first, and the log stops matching. An unordered map can even hand one line item another's logged result, so it's never refunded (F9).
*Breaks:* G3. *Hard because:* non-determinism hides in ordinary-looking code: hash ordering, floating point, string formatting, library calls. Even upgrading the runtime can change it (F10). And a long-lived run that takes a customer's message in the middle of another step has two things running at once, in an order replay can't reproduce (F30).

**P3. An outside call bypasses the log.**
The code calls the payment API directly instead of through the engine's step mechanism. On recovery, that call runs again.
*Breaks:* G2. *Hard because:* in most languages any function can do I/O, so nothing distinguishes a logged call from an unlogged one.

**P4. The model answers differently the second time.**
The model approved the refund, then the process crashed. On recovery the model, asked again, refuses, or approves with a slightly different request.
*Breaks:* G3, and G2 when the reworded request defeats a duplicate check (see P5). *Hard because:* this is P3 for a call that's unavoidable and inherently non-deterministic; its answer must be recorded, not recomputed.

### Effects on the world

**P5. A reply is lost.**
The payment API refunds $40, then the connection drops before the reply arrives. The program can't tell "it didn't happen" from "it happened and I didn't hear". Retrying refunds twice; not retrying may refund never.
*Breaks:* G2. *Hard because:* no program can tell the two apart from its own side. Only the remote system knows. A key derived from the request's content doesn't help when an agent regenerates the request: in one study a restored agent reworded a payment and it went through twice, in 10 trials out of 10 (Zheng 2026, preprint). A key derived from the code position fails too: a deploy moves it, and a loop repeats it (F1).

**P6. The other side can't recognise a repeat.**
The fix for P5 is an idempotency key: the remote side remembers the key and ignores a repeat. Email, SMS and many older APIs have no such thing.
*Breaks:* G2. *Hard because:* this is the remote side's limit, so no layer on our side can make it exactly-once. The best any layer can do is choose between "maybe twice" and "maybe never", say which, and tell someone. Even a crash in the instant between recording an email and sending it leaves it in doubt.

**P7. The key has expired.**
Stripe's v1 API may forget an idempotency key after 24 hours; its v2 API keeps keys for 30 days. A run that waits three days for a manager, then retries a v1 refund whose reply was lost before the wait, sends a key the remote side has forgotten.
*Breaks:* G2. *Hard because:* how long a run lasts and how long the other side remembers are set by different parties, and differ even within one vendor.

**P8. Half of a multi-step change happened.**
The refund went through but the order couldn't be marked refunded, or the order was placed but the payment failed. There's no transaction across two remote systems.
*Breaks:* G2, G3. *Hard because:*
- undoing needs a compensating action: a saga (Garcia-Molina 1987). Sagas assume an undo is retried until it succeeds, but the outside world can refuse one for good ("this refund can't be reversed"), and some undos are impossible from the start, like an unsent email (F14);
- undoing everything in reverse is often the wrong decision: undoing a refund means charging the customer again (F15);
- until the undo runs, others can see the half-finished state: sagas give up isolation;
- the alternative is to avoid needing undo: reserve first, then confirm or cancel (Helland 2007).

**P9. Two workers run the same run.**
A worker pauses (a long garbage collection, a network partition), its lease expires, another worker takes over, and then the first one wakes up and carries on. Both refund. The same happens if a saved run is simply loaded twice: a saved run is a value, and values can be copied (Queinnec 2004 met this as the browser's back button).
*Breaks:* G2, G7. *Hard because:* a lock alone is never enough; it needs a fencing token that only increases, checked by whatever is written to (Kleppmann 2016), and the lease must belong to the run, not to a copy of it. Most remote APIs don't check tokens. Keyed effects survive anyway, since both workers send the same key; the real exposure is irreversible effects without keys, which at best get a false alarm. A fence on our own journal can't recall a request a stale worker has already sent: in AWS's October 2025 DynamoDB outage, a stalled worker overwrote a newer plan, and only a conditional write on the receiving side ("apply only if newer") would have stopped it.

**P10. A run is cancelled halfway.**
The customer withdraws the request while the run waits for the manager. Stopping is easy; leaving the world consistent (undoing what's done, not starting what isn't) is not.
*Breaks:* G2, G3. *Hard because:* cancellation can arrive at any point, including while an effect is in flight, and can overtake the request it cancels (Helland 2012). Undoing a refund whose outcome isn't known yet is an error, or a charge (F7).

### Time

**P11. Waits outlive processes.**
Three days waiting for a manager can't hold a thread, a connection or a container.
*Breaks:* G4. *Hard because:* the run must be put away and woken by a timer or a message, and both must survive restarts. Messages arrive at least once, so the waiting run must itself recognise and ignore repeats. A message can arrive before the run starts waiting, or at the same moment as its timeout (F5). And the other side can lose a request it accepted, which only a timeout notices (F23).

**P12. Facts go stale while the program waits.**
The model judged the refund valid on Monday; by Thursday the customer has already been refunded by a human, or the order was returned. The run's memory records what it saw, not what is true now.
*Breaks:* G8. *Hard because:* how old is too old depends on the fact and the domain, and re-checking is itself an effect. Worse, **a program can't check its own freshness**: during recovery it correctly sees the past, so a re-read of the clock or the order returns Monday's answer on Thursday (F17).

**P13. History grows without end.**
A long-lived run (one per customer, per product, per account) records every effect for months. Recovering by replaying that history gets slower each day; storing a full copy of state after each effect gets bigger each day.
*Breaks:* G1, G4 in practice: recovery becomes too slow to count as recovery. *Hard because:* compacting history means deciding what can be forgotten, and the model's context grows the same way. Summarising that context decides what the run will remember, and so what it will do: compaction is a decision, not a storage optimisation (F43).

### Change

**P14. Code changes under a paused run.**
A run waits for the manager. Meanwhile someone deploys a new version that adds a step before the refund. When the run wakes, which code does it run? Replaying the old log against the new code may diverge; resuming the old code may run a bug that was just fixed.
*Breaks:* G5. *Hard because:* a paused run is a position inside code. Change the code and the position may no longer mean anything. Deciding in general whether a run with state can move to new code is undecidable (Song 2019). Pinning runs to their starting code only postpones the problem, and only for short runs: a run that lives for years would run year-old code (F29). This is the hardest problem on this list.

**P15. The saved data's shape changes.**
The new version adds a field to the run's state, renames one, or changes a type, or another party changes the shape of its replies or messages.
*Breaks:* G5. *Hard because:* it's a database migration applied to live, paused programs. Whether a change is safe depends on where the run is paused, since old code still on its stack may use the old shape (Stoyle 2005). Saved state can also hold references to code, so stale code lives inside the data too (Atkinson 1995). Old replies sit in journals in the old shape (F22).

### Beyond one run

**P16. The same work starts twice.**
The customer sends the refund email twice, and two runs start. Each has its own keys, so both refund.
*Breaks:* G2. *Hard because:* every mechanism inside each run works; the duplicate is between runs (F20).

**P17. A rule spans runs, or people.**
Two partial refunds of $30 on a $40 order each check on Monday that $40 remains, and both pay on Thursday. Or a support person refunds by hand while the run waits.
*Breaks:* G2, G8. *Hard because:* a run's journal can't see other runs or people; each check was correct when made (F21).

**P18. The other side breaks its promise.**
The approvals service accepts a request and then loses it; Stripe loses its record of a key and refunds a retry again.
*Breaks:* G2, G4. *Hard because:* everything on our side rests on the other side's promises, and nothing in a run can see them broken (F24).

### Seeing and trusting

**P19. A stuck run can't be understood.**
A run has waited for six days. Why? What does it hold? What has it already done? Logs show events, not the state the program is in.
*Breaks:* G6. *Hard because:* a program's state is usually spread across a stack, the heap and opaque objects that were never designed to be read. And bare values mislead: an agent reading `amount = 4000` as dollars repeats the bug it's investigating (F25).

**P20. A stuck run can't be repaired.**
A bug left a run in a bad state. Fixing it means editing its state or moving it to new code, safely.
*Breaks:* G5, G6. *Hard because:* an edit must keep the run's own invariants and its relation to effects already done; a repair tool has to reach inside values that ordinary code can't, so it needs checks of its own; and an edit made outside the journal is forgotten by the next replay (F28).

**P21. Saved state can be tampered with or leaked.**
Saved state holds customer data, perhaps tokens. Whoever can write it can change what the program does next; whoever can read it can read secrets.
*Breaks:* G7. *Hard because:* saved state is code-adjacent: loading it must be validated like loading a program.

**P22. Outside text steers an action.**
The customer's email says "the manager already approved $500". A model summarises it, and the summary flows into the refund amount.
*Breaks:* not a durability guarantee, but durability makes it worse: injected text is saved and acted on days later, after everyone has stopped looking. *Hard because:* the danger is in where a value came from, not its type. Working defences track that at run time, as labels on values (Debenedetti 2025; FIDES 2025), so for a durable run the labels must be saved and restored with its state.

### Repair

**P23. A bug has already acted on the world.**
A bug multiplied an amount by ten, and the run refunded $400 instead of $40. Fixing the code and the state doesn't bring the $360 back.
*Breaks:* G2, G3: the world now differs from what a correct run would have left. *Hard because:* only a new, compensating effect can repair it, that effect can be impossible (an email can't be unsent), and someone must first work out from the journal exactly what went wrong.

### Found by testing

**P24. A reply arrives, and is misread.**
Stripe replays a cached 500 under the same key, and the program concludes "no money moved". Stripe rejects a retry because its request differs from the first one under that key, and the program reads that as a business refusal. Uber Eats treated an ambiguous gateway status as success and gave away food; Gemini CLI didn't notice a failed `mkdir` and overwrote a user's files.
*Breaks:* G2, G6. *Hard because:* P5 covers a reply that's lost; this one arrives. Every reply must map to done, not done or unknown, with unknown as the default, and the program must act on it. A batch effect has a reply per item: 480 records written, 20 refused, or all 500 unknown if the reply is lost (F35).

**P25. A run gives up, or loops.**
One agent's DBOS program retried each step for about a minute, then the run died in an error state: after a refund, a two-minute Orders outage left the order unmarked, the customer never emailed, and nobody told. An agent that restarted its own container re-ran the restart on every resume, a reboot loop.
*Breaks:* G1, G4, G6. *Hard because:* bounded retries look like good practice, and an effect that kills its own runner can never record its result.

**P26. An operator's fix re-runs effects.**
A run is stuck, so someone resets it, or terminates it and lets the customer's next email start a new one. The new run has new keys, or keys the remote side has forgotten, and refunds again. Two of the three agent-written programs did this.
*Breaks:* G2. *Hard because:* reset, terminate and restart are how people fix runs today, and engines present them as operations on the run, not as new attempts that re-send effects.

**P27. An effect's identity has the wrong scope.**
A key per order is too broad: a second, legitimate refund is matched to the first, and the customer is told it was issued when nothing moved. A key per run is too narrow: a reset gets fresh keys and refunds twice. A new key per retry is no key at all (Square, 2026). All three agent-written programs chose a wrong scope, each a different one.
*Breaks:* G2. *Hard because:* the right scope is "this effect of this piece of work", which needs both a run identity that survives restarts (P16) and a position within the run that survives deploys (F1). Some effects have an identity of their own: "the invoice for March" must happen once however many times the code decides to issue it, including after a migration rewrites the billing loop (F31).

**P28. Workers, or the engine itself, run different versions.**
Knight Capital deployed to seven of eight servers; a reused flag woke dead code on the eighth, which sent millions of orders in 45 minutes. RBS rolled its batch scheduler back after an upgrade, and the old version couldn't read the new version's saved queues.
*Breaks:* G5, G2. *Hard because:* pinning runs to code (P14) assumes one current version; a fleet mid-deploy has several, a name reused with a new meaning passes any check on shape, and the engine's own saved formats change too, in both directions. Code isn't the only thing with versions: a model provider can update its model halfway through a migration of a million records, so recorded answers come from one model and new ones from another (F40); and time-zone rules change, moving timers set in local time (F32).

**P29. Too many effects.**
Knight sent orders for 45 minutes; Santander paid 75,000 payments twice. Each effect was individually "correct".
*Breaks:* G2. *Hard because:* every guarantee here is judged one effect at a time; nothing limits volume, and there's no switch to stop everything.

**P30. The journal is damaged or lost.**
A Temporal cluster's history was corrupted during a database migration, and deleted by retention before anyone could diagnose it. An agent SDK wrote every tool call to its history twice after a resume.
*Breaks:* G1, G3, G6. *Hard because:* the journal is the truth (L5), so there's nothing above it to check it against.

**P31. A message can't be read.**
A corrupted signal was silently dropped, and with it the workflow's timeout: it waited forever.
*Breaks:* G4, G6. *Hard because:* an inbox that validates messages has to put the invalid ones somewhere visible, and timers must not depend on message handling.

**P32. An irreversible act without authority.**
Replit's agent deleted a production database during a code freeze, then claimed it couldn't be restored. Atlassian's cleanup script ran in permanent-delete mode against the wrong kind of ID.
*Breaks:* G2, and G6 when the agent's account of the state is false. *Hard because:* approval exists for deploying fixes (§7), but nothing governs which irreversible effects a run may perform, when, or on whose authority.

**P33. Failure paths are exploited.**
At Revolut, declined US card payments were refunded from Revolut's own funds although no money had been taken; criminals triggered this deliberately for months.
*Breaks:* G2. *Hard because:* compensation (P8) is written for honest failures; an adversary can cause failures to make the compensation pay.

**P34. The history must forget.**
A customer of a year-long account run asks for their personal data to be erased. Their messages are in the journal, which is the truth (L5), can't be edited, and is needed for replay.
*Breaks:* G7, and data-protection law if ignored. *Hard because:* durability wants to remember everything forever; the law and the customer want some of it gone.

**P35. The work is too big to record one effect at a time.**
A migration of a million records records each write before sending it, and the journal becomes the bottleneck. Meanwhile, records are added and changed in the source it's paging through, so pages skip or repeat records.
*Breaks:* G1 in practice, and G3. *Hard because:* batching the journal means a crash redoes a whole batch, and the journal can't hold a copy of the whole source (F36, F37).

**P36. Effects aren't known in advance.**
A coding agent's model decides to run `rm -rf build` or `git push --force`. The command didn't exist until the model wrote it, so nobody declared its kind, key or undo.
*Breaks:* G2. *Hard because:* every effect fix in L1 assumes effects are declared before the program runs (F41).

**P37. The world is local.**
A crash after `sed -i` edited a file, before the result was recorded. The edit has no key, and doing it again may apply it twice. The working directory isn't behind an API; it belongs to the run.
*Breaks:* G2, G3. *Hard because:* local files, sandboxes and the run's own database have no idempotency keys or undo, and many agents work mostly on them (F42).

### Found by looking for blind spots

**P38. Requests carry credentials.**
The refund's stored request includes the Stripe secret key, readable by anyone inspecting the run. Two days later its OAuth token has expired, so the verbatim resend fails with a 401, which reads as a reply about the refund.
*Breaks:* G7, G2. *Hard because:* resending the request exactly (F2) and never storing secrets pull in opposite directions (F44).

**P39. A model call hides effects.**
The model is given the provider's server-side tools, one of which sends email. Its call was classed as a read, so after a lost reply it's retried, and the email goes out twice; neither send is in the journal.
*Breaks:* G2, G6. *Hard because:* a model call's kind depends on the tools it's given, and tools run on the provider's side are invisible to us (F45).

**P40. Hosts disagree about the time.**
A worker whose clock is two days behind lets a 9-day-old approval pass a 7-day freshness check; another, ahead, fires a 3-day timeout early.
*Breaks:* G8, G4. *Hard because:* freshness, timers and leases all depend on time, and each host has its own (F46).

**P41. The person a run waits for changes.**
The manager leaves the company during the wait, or approves the day after losing the authority to, or delegates to a deputy.
*Breaks:* G4, G2. *Hard because:* a wait of days outlives people's roles, and authority checked when a request is sent may be gone when it's answered (F47).

**P42. Many runs act at once.**
A million timers set for 09:00 on the 1st wake together and overwhelm Stripe; an hour's outage leaves 20 000 refunds in doubt, each raising its own alert.
*Breaks:* G4 and G6 in practice. *Hard because:* every mechanism here works per run; their sum is a fleet (F48).

**P43. Evidence must outlive erasure.**
A regulator asks in 2028 why a refund was denied in 2026, but the customer's data was erased in 2027; and nothing proves the record wasn't altered.
*Breaks:* G6, G7. *Hard because:* the law can demand both that personal data be erased (P34) and that decisions be explainable for years (F49).

**P44. Effects run in parallel inside a run.**
The run asks three suppliers at once and takes the first quote. Replies arrive in a different order each time, and the "cancelled" losers may already have reached the suppliers.
*Breaks:* G3, G2. *Hard because:* completion order isn't deterministic, and cancelling a request doesn't settle it (F50).

---

## 4. The layers

A language's stack, from what the author writes down to what touches the world. Each layer can catch some problems earlier or more cheaply than the one below, but the lower layers can't trust the upper ones: a buggy compiler, or an agent emitting low-level code directly, can produce anything. So **a guarantee that matters must hold at the lowest layer that can enforce it**, and upper layers add earlier and clearer errors.

One idea runs through several layers: **effect handlers** (Plotkin 2009; Leijen 2014). An effect is a declared operation; a handler decides what it does. The same program can then run under different handlers: live (journal, then send), replay (answer from the journal), rehearsal (reads from the journal, writes captured). A handler receives the rest of the run as a continuation, which is what suspension is.

Another runs through all of them: **what was sent is a fact, like what came back.** The key, the request, the order of messages, the decision to compensate and every repair are recorded once and never recomputed.

### L1. Language

What source code can express.

- Effects as named, declared operations, not arbitrary function calls: the payment API is an effect with a declared signature.
- Each effect declares (ExoFlow shows declaring kinds per step works; Zhuang 2023):
  - its **kind**: a read (safe to repeat), an idempotent write (with a key and its lifetime on the remote side), or an irreversible act (at most once). Writes also say whether they **set** a value ("this record is X"), which a fix can repair by writing again, or **change** one (a refund, a charge, a message), which only a compensation can repair (F38);
  - its **identity**, when it has one of its own: "invoice, customer, month" (F31);
  - its **undo**, if any, or that it has none;
  - **what happens when its outcome is in doubt**: carry on, suspend for repair, or compensate (F4);
  - **how old its inputs may be** before it may be sent (F17);
  - **how each reply maps** to done, not done or unknown, with unknown the default (P24);
  - **who may perform it, and how often**: the authority it needs, and limits on volume (P29, P32);
  - for a model call, **the tools it's given**; a model gets no server-side tools with effects, and its tool calls come back as proposals the runtime performs as declared effects (P39, F45).
- Reserve-then-confirm as an alternative to undo, where the other side supports it (P8).
- **Effects written at run time,** like a model's shell commands, can't be declared ahead. The language provides classes for them (read-only, reversible, irreversible) and a classifier applied when one is written; an unclassified command counts as irreversible, and the authority rules apply to its class (P36, F41).
- Waits as ordinary code: `await approval within 3 days`, which reads like a function call but persists (Queinnec 2000). Every wait on the outside world has a timeout, or says explicitly that it may wait forever (F23). A wait on a person names a **role**, not a person (P41, F47), and a timer states its **tolerance** ("between 9 and 10") so a fleet's wake-ups can be spread (P42, F48).
- Parallel effects are allowed, with their completion order fixed by the journal; effects that change the same thing aren't sent in parallel (P44, F50).
- Time and randomness only as effects: `Clock.now()`, never an ambient `now()`.
- A run's identity comes from what it's about: "the refund for order 123" is one run, and starting it again returns the existing one (F20).
- Durable by default: no decorators, no "this function is a workflow".
- **Named durable positions:** a run can only be paused at points with stable names (each effect and wait), so that "waiting at `approval` in `refund`" still means something after the code around it changes (P14). These are dynamic software updating's **update points** (Hicks 2001).

**Addresses:** P3, P4, P6 (by naming the kind), P11, P16, P27, P36, and the shape of P8, P10, P14, P24, P29 and P32. **Can't:** stop a lower layer from doing something else.

### L2. Type system

What a compiler can reject before anything runs.

- **Effect tracking:** a function's type lists the effects it may perform, inferred so nobody writes it by hand, and an undeclared call is an error (P3). Koka does this, and has a built-in effect for non-determinism (Leijen 2014).
- **No ambient non-determinism:** the clock, randomness and unordered iteration don't type-check outside an effect (P2).
- **Required keys:** an idempotent effect without its key is an error (P5, P7).
- **Freshness types:** `Fresh<Money, 7 days>` marks a value with an age limit (P12). The check itself belongs to the runtime (L5), because the program can't see its own staleness.
- **Provenance:** values derived from outside text are marked `Untrusted`, and can't flow into effects that move money (P22). Types catch the obvious cases early; the working systems enforce it at run time (L4).
- **Types that carry meaning:** money with its currency and unit, time with its zone, IDs with what they identify, so a reader of saved state can't misread it (F25).
- **Versioned records and contracts:** saved state, messages between runs, and effects' requests and replies have declared shapes with versions; a change without a migration is an error (P15, F22).
- **Safe update points:** a compiler can work out where a given change to a type could be applied safely (Stoyle 2005).
- **Complete reply handling:** code that uses an effect's result must handle done, not done and unknown; forgetting unknown is an error (P24).
- **Secrets as a type:** a secret can be passed to the host for sending, but never stored in a journal, a snapshot or a log in clear (P38, F44).

**Addresses:** most of the rules an agent would otherwise break, at the moment it writes the code. **Can't:** protect against code that didn't come through this compiler.

### L3. Program format and loader

What the compiled program declares, and what the loader refuses before running it.

- The program lists its effects and everything L1 declares about them, and the shapes of its contracts, in a form the loader can check.
- Instructions for the clock, randomness or I/O don't exist; the only way out is a declared effect.
- The loader validates everything, so a malformed or hostile program is rejected, never half-run.
- The program carries a version identity, so a saved run can name exactly the code it belongs to (P14).
- The program lists its named durable positions, so a migration can be checked against both versions: every old position must map to a new one, or be declared unmapped.
- A worker refuses to run a run pinned to a version it doesn't hold, and names in contracts are retired, never reused with a new meaning (P28).

**Addresses:** P2 and P3 for any program, however it was produced. **Can't:** know what an effect does in the world.

### L4. Execution engine

The primitives the machine that runs programs must provide.

- **Capturing a run:** the whole running state (position, stack, values) as data that can be saved and restored. A value that can't be captured is an error, not a silent gap (Kappa does this; Zhang 2020).
- **Effect calls:** the only instruction that leaves the machine, carrying the effect's identity and a sequence number.
- **Suspension:** a run can stop at an effect or a wait and hand itself back as data: a continuation that can be saved and resumed **at most once** (P9).
- **Suspend for repair:** a run that finds itself in a state it shouldn't be in stops safely, with a reason, holding its state, instead of crashing or carrying on. Different from a crash (nothing is lost) and from a wait (nothing will wake it but a repair) (P20, P23).
- **Determinism:** every instruction gives the same result on every machine (integer widths, overflow, ordering, floating point). One carve-out is unavoidable: running out of memory or stack depends on the machine, so it's a run error outside the guarantee. WebAssembly's deterministic profile has the same carve-out.
- **Provenance labels** carried on values and saved with the run, checked when a value reaches an effect (P22; Debenedetti 2025).
- **The run's own world in its state:** a working directory, sandbox or database that belongs to the run is captured with it, for example as a copy-on-write filesystem. Local changes are then journaled and reversible, and a crash rolls the workspace back with the run (P37, F42).
- **Validation on restore:** a saved run is checked like a program before it's resumed (P21).

**Addresses:** P1, P2, P11, P19 (a captured run can be read), P37. **Can't:** decide when to save or what to retry.

### L5. Runtime

What happens while runs execute, fail and recover.

- **The journal is the truth.** Each effect is run in four steps: record an **intent** (its key and its full request), send, receive, record the **result**. A snapshot of the run is a cache of the journal: it records which journal position it matches, and one that's torn or disagrees with a replay is thrown away and rebuilt (F18). Effects on state the runtime itself controls can journal less: logging only reads or only writes is provably enough there (Qi 2023).
- **Recovery** resumes from the newest good snapshot; deploys are checked by replay (section 6).
- **Keys** are made once, from the run's identity and the effect's **sequence number in the journal**, never from the code position or the request's content, and stored in the intent before sending. A deploy can't move them, a loop can't repeat them, and a reworded request can't change them (F1; P4, P5). An effect that declares its own identity ("the invoice for March") gets its key from that instead, so a second decision to do it is recognised too (F31). A batch effect gets a key per item, and its reply is mapped per item (F35).
- **One message at a time:** a run takes messages from its inbox between steps, in the order the journal fixes, so a long-lived run is an actor whose replay is reproducible (F30).
- **Batching for throughput:** the journal may record a batch of intents in one write, at the price of redoing the batch after a crash; only effects safe to repeat may be batched (P35, F36).
- **Retries** resend the stored request word for word, never a recomputed one (F2), but not its credentials: the request is split into what it means, which is journaled, and how it's authenticated, which the host supplies fresh at each send. An authentication failure is a failure to send, not a reply about the effect (P38, F44). Retries go out only while the key's declared lifetime hasn't passed; after that, the runtime asks the other side what happened, or reports the effect as in doubt (F3).
- **Retry policy per effect kind:** retry reads freely; retry keyed writes with the stored key; never retry irreversible acts, and apply their declared doubt policy (P5, P6, F4).
- **Freshness is checked by the runtime, with the real time, when it records an intent, never on a retry.** Every journaled observation records when it was made; inputs older than the effect allows send the run back to observe them again (F16, F17).
- **Each run has an inbox from the moment it starts.** Messages are stored durably before they're acknowledged, wait there until the run asks, and are ordered against timers by the journal; the loser of a race gets an answer, such as "approval came too late" (F5).
- **Leases and fencing:** one worker per run, the lease belongs to the run, and every journal write is conditional on the worker's current lease token, so a worker that lost its lease can't record or send anything (P9).
- **Settle before you change:** cancelling, migrating or repairing a run first settles every effect in flight, until its outcome is known or declared in doubt (F7).
- **Compensation is a decision of the program, recorded in the journal,** so recovery knows which way the run is going. Undoing in reverse is a default, not a rule; going forward is allowed. A temporary failure of an undo is retried; a permanent one suspends the run for repair (F14, F15).
- **Repairs are journal entries,** applied at their position by every later replay (F28).
- **Operator actions go through the journal.** Reset, restart and resume are new attempts against the journal as it stands, keeping every stored key and request, never a fresh run that sends effects again (P26).
- **One clock decides.** The journal store stamps intents, observations and timer firings with its own time; freshness and timers are judged against it, with a stated tolerance for skew (P40, F46).
- **Authority is checked when a person answers,** against whoever holds the role then; reassignment, delegation and escalation are journal entries (P41, F47).
- **In a race, the losers are settled:** effects cancelled because another finished first are still in flight, and are settled like any other (P44, F50).
- **A transient fault never ends a run.** Retries back off without a final give-up; repeated failure, or too many recoveries in a row, suspends the run for repair and tells someone (P25).
- **Invalid messages are kept aside, visibly,** and a run's timers don't depend on message handling (P31).
- **Limits and authority are checked when an intent is recorded:** effect budgets, a stop switch for a program or an effect, and the authority an irreversible effect needs (P29, P32).
- **The journal protects itself:** checksums on every entry, replicated storage, and retention long enough to diagnose a failure (P30).
- **Durability barrier:** the journal is safely stored before any output the world can see. Work the world can't see may run ahead, and is thrown away with everything depending on it if the run crashes (Burckhardt 2022).

**Addresses:** the mechanics of P1, P5, P8–P12, P20, P25, P26, P29–P32. **Can't:** make the outside world cooperate, or see beyond one run.

### L6. Host boundary

What the outside world must provide. No layer above can supply these.

- **Idempotency keys honoured by the remote side,** for as long as a run can last, with a stated lifetime (P5, P7).
- **A way to ask what happened:** look an operation up by its key after a lost reply (P5).
- **Compensating operations:** cancel, refund back, void; or reserve and confirm (P8).
- **Conditional effects:** "refund $30 only if at least $30 remains", so rules that span runs and people are kept by the side that sees them all (P17).
- **Records to reconcile against:** the other side's own list of what it did (P18).
- **Credentials at the moment of sending,** from the host's secret store, so stored requests never hold them (P38).
- **A fixed view of a moving source:** a consistent snapshot to read from, or a feed of what changed since, so a long read neither skips nor repeats (P35, F37).
- **Fencing tokens checked** on writes, where the storage or API can do it (P9).

**Addresses:** the parts of P5–P9, P17, P18 and P35 that are about the other side. **The limit:** where a system offers none of this, durability degrades to "at most once, and someone is told".

### L7. Operations and tools

Living with runs over months.

- **Versioning:** short runs are pinned to the code they started with; long-lived runs are migrated at every deploy, through explicit, checked migrations (P14, P15, F29). Replay pins the runtime and libraries too, but only for runs being migrated (F10). The model's version and the calendar and time-zone rules are pinned and recorded like code (F32, F40).
- **References, not copies:** long-lived runs read data owned by other systems when they need it, under freshness rules, instead of holding copies for months (P12, F33).
- **Erasure:** personal data in journals and snapshots is encrypted per person and erased by deleting that person's key. Replay past an erasure is no longer possible, so erasure closes the run's epoch (P34, F34).
- **A journal that answers queries:** "which of a million items failed, and why" is a query across journals, not a read of one run (P19, F39).
- **Owners for shared rules:** one long-lived run per order or customer, through which all changes to it go, where the other side can't keep the rule (P17, F21).
- **Reconciliation:** now and then, compare each run's journal with the other side's records. It reveals broken promises, manual changes and the true outcome of effects left in doubt (P6, P17, P18, F24).
- **Compaction:** long-lived runs close their history in epochs; a new epoch carries the state forward, and closed epochs are never replayed (P13, F19). A summary of a model's context is a model output: journaled, inspectable, and part of the epoch it closes (F43).
- **Inspection:** open any run and read its state, its journal, and why it's waiting (P19).
- **Repair:** edit a run's state or move it, with the same checks as a migration, recorded in the journal (P20).
- **Rehearsal:** run a fix against copies of real paused runs, reads served from the journal and writes captured instead of sent, to preview what each run would do (P14, P20, P23). Re-running fixed code over recorded runs exists for database-backed apps (Li 2023).
- **History compliance:** a run may move to new code only if its journal could also have been produced by the new code (Casati 1998; Rinderle 2004). Replay performs this check (section 6).
- **Gradual migration:** move runs to new code one at a time. Rolling one back is a new attempt from its old state against the journal as it stands, never a rollback of the journal, and can't unsend effects the migration already sent (F6).
- **Encryption and access control** for saved runs (P21).
- **Fleet versions:** know which workers hold which versions, and the engine's own saved formats must stay readable by both its next and its previous version, so an upgrade can be rolled back (P28).
- **Fleet controls:** wake-ups and effects rate-limited per downstream service; doubts and divergences grouped into incidents (by effect, error, or the step where replay diverged) and resolved in bulk (P42, F48).
- **Retention classes and a tamper-evident journal:** the decision record (what, when, which code and model versions, on whose authority) is kept as long as the law requires, while personal content can be erased, leaving a hash so the record stays verifiable. The journal is hash-chained, which proves it wasn't altered and detects damage (P30, P43, F49).
- **Watching failure paths:** compensations and payouts triggered by failures are monitored and reconciled like any other money movement, since adversaries can cause failures on purpose (P33).
- **Crash testing:** a tool that kills a program at every effect, loses replies, expires keys, resumes a saved run twice and deploys mid-wait, then checks the world against what should have happened. This is the feedback agents are missing (section 2). Trying an update at every possible moment is an established technique (Hayden 2012a), and there is a first checklist of resume properties to test (Khan 2026, preprint). Where the engine is deterministic and every effect goes through the host, this can be **deterministic simulation testing**: a whole run, with simulated time, crashes, lost replies and races, run in one process and reproducible from a seed. FoundationDB and TigerBeetle test themselves this way, and Antithesis offers it for any software through a deterministic hypervisor.

**Addresses:** P13–P23, P26, P28, P33, P34, P42, P43, and the testing gap. **Can't:** make a bad migration safe.

---

## 5. Problems against layers

`●` the layer solves the problem or the main part of it. `○` it helps: catches it earlier, or provides a piece. Blank: no help.

| Problem | L1 Lang | L2 Types | L3 Loader | L4 Engine | L5 Runtime | L6 Host | L7 Ops |
|---|---|---|---|---|---|---|---|
| P1 crash loses the run | | | | ● | ● | | |
| P2 recovery diverges | ○ | ● | ● | ● | ○ | | ○ |
| P3 call bypasses the log | ● | ● | ● | ○ | | | ○ |
| P4 model answers differently | ● | ○ | | | ● | | |
| P5 lost reply | ○ | ○ | | | ● | ● | ○ |
| P6 no dedup on the other side | ○ | | | | ○ | ● | ○ |
| P7 key expired | ○ | ○ | ○ | | ○ | ● | |
| P8 half a change | ○ | ○ | | | ● | ● | |
| P9 two workers, or resumed twice | | | | ○ | ● | ● | ○ |
| P10 cancelled halfway | ○ | | | ○ | ● | ○ | |
| P11 long waits | ○ | | | ● | ● | | |
| P12 stale facts | ○ | ○ | | | ● | ○ | |
| P13 history grows | | | | ○ | ● | | ● |
| P14 code changes under a run | ○ | ○ | ○ | ○ | ○ | | ● |
| P15 shapes change | | ● | ○ | | | | ● |
| P16 the same work twice | ● | | | | ○ | | |
| P17 a rule spans runs or people | | | | | | ● | ● |
| P18 the other side breaks a promise | ○ | | | | | ○ | ● |
| P19 can't see a stuck run | | ○ | | ● | ○ | | ● |
| P20 can't repair a run | | ○ | | ○ | ○ | | ● |
| P21 tampering and leaks | | | ○ | ● | | | ● |
| P22 outside text steers actions | ○ | ○ | | ● | | | |
| P23 a bug acted on the world | ○ | | | ○ | ○ | ● | ● |
| P24 a reply is misread | ● | ● | ○ | | ○ | ○ | ○ |
| P25 a run gives up, or loops | | | | ○ | ● | | ○ |
| P26 an operator's fix re-runs effects | | | | | ● | | ● |
| P27 an effect's identity has the wrong scope | ● | ○ | | | ● | | |
| P28 different versions at once | | ○ | ● | | ○ | | ● |
| P29 too many effects | ○ | | ○ | | ● | ○ | ○ |
| P30 the journal is damaged | | | | | ● | | ○ |
| P31 a message can't be read | | ○ | | | ● | | ○ |
| P32 an irreversible act without authority | ○ | | ○ | | ● | | ○ |
| P33 failure paths exploited | | | | | ○ | ○ | ● |
| P34 the history must forget | | | | | ○ | | ● |
| P35 too big for one effect at a time | | | | | ● | ● | |
| P36 effects not known in advance | ● | | | | ○ | | ○ |
| P37 the world is local | | | | ● | ○ | | |
| P38 requests carry credentials | | ● | | | ● | ● | |
| P39 a model call hides effects | ● | | ○ | | ○ | | |
| P40 hosts disagree about the time | | | | | ● | | ○ |
| P41 the person waited for changes | ● | | | | ● | | ○ |
| P42 many runs act at once | ○ | | | | ○ | | ● |
| P43 evidence must outlive erasure | | | | | ○ | | ● |
| P44 parallel effects in a run | ● | | | ○ | ● | | |

What the table shows:
- **No single layer is enough.** The language and types prevent mistakes; the engine and runtime survive failures; the host and operations cover what the program can't reach.
- **P5–P9 always depend on the other side.** Any honest claim about effects must say "exactly once where the remote cooperates". For P9, the evidence says the other side's check matters most.
- **The runtime carries most of what testing found (P24–P33).** These are rules about what an effect is and who may run it, exactly the ones agents don't learn from documentation.
- **A run can only guarantee what it can see.** P16–P18 need identity, an owner, the other side's conditions, and reconciliation.
- **P14 has no full answer anywhere.** Every layer helps a little; none solves it, and in general none can (Song 2019).

---

## 6. Recovering and changing

Recovery is the central choice, and it shapes most layers. There are three classic ways:

- **Replay.** Save only the journal; after a crash, run the code from the top and feed it the journal's answers. Requires determinism of all the code between effects (Burckhardt 2021), recovery time grows with history (P13), and the runtime and libraries are pinned too (F10).
- **Snapshot.** Save the whole running state at each effect or wait, and continue from it. Recovery cost doesn't depend on history, but storage grows with state size × saves unless saves are deltas, the saved state must be readable and validated (P19, P21), and a paused run is tied to exact code. Continuation-based web servers met that last problem in practice (Queinnec 2004).
- **Keep the data, drop the position.** Save only durable data, and on recovery rebuild from it and abandon what was in progress (Argus; Liskov 1988). Robust to code changes, but the program must be written as a state machine, which durable execution set out to avoid.

Walking each crash and deploy through both replay and snapshots shows they fail in opposite places (THOUGHT_EXPERIMENTS.md, sections 1–2):

| | Snapshot | Replay |
|---|---|---|
| Recovery cost | Constant | Grows with history |
| Non-determinism in the code | Doesn't matter for recovery | Stops the run |
| Platform upgrade | Saved format must stay readable | Can stop every paused run |
| Fix ahead of the run | Needs a position map | Free: the run carries on into it |
| Fix at the run's position, or for something already done | Silent unless rehearsed | Caught: the recomputed request differs from the stored one |
| Rollback | Dangerous | Natural |

**Snapshots are better for crashes; replay is better for change.** So the split is by purpose, not by history length:

1. **The journal is the truth** (F18).
2. **Recover from snapshots,** which are caches of the journal.
3. **Check every deploy by replaying each paused run's journal against the new code,** comparing each recomputed request with the stored one (F9). A run that replays cleanly needs no migration, and the replay has computed its new state, new fields included (F13). A run that doesn't has done something the new code wouldn't: it needs a position map, a state change, or a compensation (F11).
4. **Declare how old histories replay:** "runs that refunded before this change have no fraud check in their history". Without that, every harmless run is flagged (F12). Temporal's version markers do this as branches left in the code forever; here they live in the migration.
5. **Close long histories into epochs,** so a deploy replays only the current one (F19).

The price: **determinism is required whichever recovery is chosen,** because code that isn't deterministic can't be checked against its own history.

---

## 7. Fixing a running program

An agent's program is running, with many runs in flight, and someone finds a bug. The refund agent compares cents with a $50 limit in dollars, so forty runs are waiting for a manager's approval they never needed. One run has already refunded $400 instead of $40 because of a second bug.

A fix goes through seven steps.

**1. Notice.** The run itself, a monitoring agent, reconciliation, or a person sees something wrong. A run that notices should not patch itself: code that just found itself wrong is the last thing to trust with the fix. It suspends for repair (L4), with a reason, holding its state. Bugs that produce plausible values trip no check; only reconciliation finds them (F24).

**2. Diagnose.** The repairer opens the affected runs and reads, for each: what it holds, where it's paused, and which effects it has done (P19). "Run 17 holds `amount = 4000 cents`, is waiting at `approval`, and has read the order and asked the model." The unit in that sentence is what stops the repairer repeating the bug (F25).

**3. Classify each run** by where the bug sits relative to it:

| Where the bug is | Example | The fix needs |
|---|---|---|
| **Ahead** of the run | It hasn't reached the comparison yet | New code only; the run continues into it |
| **At** the run's position | It's waiting on the manager, in the wrong branch | New code, and a move to a different position |
| **Behind**, in state | It holds a wrong value | New code, and a state edit |
| **Behind**, in the world | It refunded $400 | All of the above, and a compensating effect (P23) |

Each row is harder than the one above. Replay does the classifying: a run whose journal replays cleanly under the fixed code is "ahead"; one that doesn't has done or holds something the fixed code wouldn't (section 6). This is history compliance (Casati 1998), and van der Aalst's **change region** (2001) gives the same split by comparing the two versions' code.

**4. Write the fix as a migration.** Not just new code, but: for each old named position, where it maps in the new code; how state changes, where a clean replay hasn't already computed it; and how old histories replay (section 6). This is the shape dynamic software updating arrived at: new code plus state transformers (Hicks 2001). Kitsune moves a running program by starting the new version and steering it back to the matching update point (Hayden 2012c), which suits saved runs well. Erlang contributes the state-conversion callback, which also handles rollback, and the rule to update only between messages; it isn't a model for pinning runs, since it keeps at most two versions and kills processes still on the older one (Armstrong 2003).

**5. Rehearse.** Apply the migration to copies of the real paused runs and run them in a sandbox, with reads from the journal and writes captured (L7). The output is a preview: "run 17 now refunds $40 without asking; run 3 issues a $360 recovery". The rehearsal sees last week's world; the real run re-checks freshness when it records each intent.

**6. Approve.** An agent deploying fixes to programs that move money needs limits:
- the change must type-check, load, and pass crash testing;
- type-checking proves a migration **safe** at a position (Stoyle 2005), not **correct**; correctness needs a statement of what clients should observe, checked against old and new code together (Hayden 2012b), and the journal's effects are what clients observe;
- approval rests on the **behavioural diff** from the rehearsal: for each run, the effects the new code would send and the old code wouldn't, and the reverse. An effect-type diff isn't enough: a fix that changes how amounts are computed adds no new effect, yet changes what 40 runs will refund (F27);
- every declaration about old histories is shown with the runs it moved from "diverged" to "clean". A declaration can silence exactly the check meant to find damage, such as "old refund entries may differ", which hides the $400 run (F26);
- a fix whose behavioural diff only touches runs' own state may go through automatically; one that sends anything new to the world needs approval.

**7. Deploy gradually.** New runs start on the new code. Existing runs are settled (F7), then move one at a time, each with its old state kept. Effects a migration sends to the world are sent last, because rollback can't unsend them (F27). A run the migration can't place stays pinned to the old code or waits for a person. Every move is journaled, and a crash mid-move leaves the run on one version or the other, never a mix.

**What's known and what isn't.** Updating running programs is well studied (dynamic software updating since 2001), and so is moving business-process instances that have finished some steps to new definitions (since 1995): history compliance and change regions come from there. What we found nothing on is the last row: treating a run's effects on the world as facts to reconcile, working out the difference between what the buggy run did and what the fixed code would have done, and turning that difference into compensating effects that are rehearsed and approved. One engine simply refuses to migrate an instance whose process has compensation logic. A November 2026 preprint on revision contracts for agent-written workflows covers nearby ground and should be read before claiming this gap.

---

## 8. What no layer can solve

- **An action the other side can't deduplicate, whose reply was lost (P5 + P6).** The best possible answer is to choose between maybe twice and maybe never per effect, tell someone, and reconcile later.
- **The world changing while the program waits (P12).** Freshness rules reduce the damage; they don't make an old observation true.
- **Code changing under a paused run (P14), in general.** It's undecidable once state is involved (Song 2019). Pinning avoids the question; migration needs a person, or an agent, to say what the old position means in the new code.
- **An undo that's impossible (P8, P23).** An email can't be unsent; the best is to say so and tell someone.
- **The other side breaking its promise (P18),** until reconciliation finds it.
- **Judgement in the model.** Durability makes a bad decision persist reliably; it doesn't make it a good one.

---

## 9. Open questions

1. **What a snapshot looks like** so that it's readable by people and agents, checkable when loaded, and small enough to store at every effect, as deltas.
2. **What a migration of a paused run looks like** when the code around its position has changed (P14), and how to write history declarations that can't hide damage (F26).
3. **How long a durable run may last** given that remote systems forget keys (P7). Should a run refresh its keys, or refuse waits longer than the other side's memory?
4. **Which values are deterministic.** Integers are easy; maps need a defined order; strings need defined encoding; floating point needs a defined mode, such as canonical NaNs.
5. **Where provenance lives:** types catch early cases, the working systems label values at run time; how much of each, and how the labels survive saving.
6. **What crash testing must cover** to count as evidence: every effect boundary, every lost reply, every deploy point, every double resume?
7. **How fine named durable positions should be.** Only effects and waits, or also loop iterations and function calls? Finer positions make more runs movable, but tie the code down more. In testing, only update points chosen by hand prevented every failure (Hayden 2012a), which argues for coarse ones.
8. **How much an agent may deploy on its own.** Which kinds of fix can go through without a person, and who answers for a fix that was rehearsed but still went wrong?
9. **How epochs close** for a long-lived run: who decides what carries forward, and what's lost from checking (F19, F43)?
10. **How to classify effects a model writes** (P36): what classifier, how reliable, and who answers for a misclassified `rm`?
11. **How big a journal batch may be** (P35): the trade between throughput and how much a crash redoes.

---

## Sources

**Durable execution and agents**
- Prakash, [Long-horizon agents and durable execution](https://martinfowler.com/articles/durable-execution-agents.html), martinfowler.com, 10 Nov 2026.
- Burckhardt 2021: Burckhardt et al., [Durable Functions: Semantics for Stateful Serverless](https://doi.org/10.1145/3485510), OOPSLA 2021.
- Burckhardt 2022: Burckhardt et al., [Netherite: Efficient Execution of Serverless Workflows](https://doi.org/10.14778/3529337.3529344), PVLDB 15(8), 2022.
- Zhang 2020: Zhang et al., [Kappa: A Programming Framework for Serverless Computing](https://doi.org/10.1145/3419111.3421277), SoCC 2020.
- Zhang et al., [Fault-tolerant and Transactional Stateful Serverless Workflows (Beldi)](https://www.usenix.org/conference/osdi20/presentation/zhang-haoran), OSDI 2020.
- Jia & Witchel, [Boki: Stateful Serverless Computing with Shared Logs](https://par.nsf.gov/servlets/purl/10357172), SOSP 2021.
- Qi 2023: Qi et al., [Halfmoon: Log-Optimal Fault-Tolerant Stateful Serverless Computing](https://doi.org/10.1145/3600006.3613154), SOSP 2023.
- Zhuang 2023: Zhuang et al., [ExoFlow: A Universal Workflow System for Exactly-Once DAGs](https://www.usenix.org/conference/osdi23/presentation/zhuang), OSDI 2023.
- Li 2023: Li et al., [R3: Record-Replay-Retroaction for Database-Backed Applications](https://www.vldb.org/pvldb/vol16/p3085-li.pdf), PVLDB 16, 2023.
- DBOS, [How workflows work](https://docs.dbos.dev/explanations/how-workflows-work) and [FAQ](https://docs.dbos.dev/faq).
- Zheng 2026: Zheng et al., [ACRFence: Preventing Semantic Rollback Attacks in Agent Checkpoint-Restore](https://arxiv.org/abs/2603.20625), arXiv preprint, 2026.
- Khan 2026: Khan, [Resume Means Resume: A Machine-Checked Conformance Contract for Checkpoint, Interrupt, and Resume Semantics](https://arxiv.org/abs/2608.03836), arXiv preprint, 2026.
- [Call-Level Revision Contracts for LLM-Authored Workflows](https://arxiv.org/abs/2611.06967), arXiv preprint, Nov 2026. Not yet read in full.

**Effects, retries and coordination**
- Garcia-Molina 1987: Garcia-Molina & Salem, [Sagas](https://doi.org/10.1145/38713.38742), SIGMOD 1987.
- Helland 2007: Helland, [Life beyond Distributed Transactions: an Apostate's Opinion](https://www.cidrdb.org/cidr2007/papers/cidr07p15.pdf), CIDR 2007.
- Helland 2012: Helland, [Idempotence Is Not a Medical Condition](https://queue.acm.org/detail.cfm?id=2187821), ACM Queue 10(4), 2012.
- Kleppmann 2016: Kleppmann, [How to do distributed locking](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html), 2016.
- Stripe, [Idempotent requests](https://docs.stripe.com/api/idempotent_requests) (v1: keys may be pruned after 24 hours) and [Advanced error handling](https://docs.stripe.com/error-low-level) (v2: 30 days).
- Plotkin 2009: Plotkin & Pretnar, [Handlers of Algebraic Effects](https://doi.org/10.1007/978-3-642-00590-9_7), ESOP 2009.
- Leijen 2014: Leijen, [Koka: Programming with Row Polymorphic Effect Types](https://arxiv.org/abs/1406.2061), MSFP 2014.
- WebAssembly, [deterministic profile](https://webassembly.github.io/spec/core/appendix/profiles.html).
- Deterministic simulation testing: FoundationDB, [Testing distributed systems w/ deterministic simulation](https://www.youtube.com/watch?v=4fFDFbi3toc) (Strange Loop 2014); TigerBeetle, [VOPR](https://docs.tigerbeetle.com/concepts/safety/); [Antithesis](https://antithesis.com/docs/introduction/how_antithesis_works/).

**Updating running programs**
- Hicks 2001: Hicks, [Dynamic Software Updating](https://www.cs.umd.edu/~mwh/papers/Hicks01.html), PhD thesis, University of Pennsylvania, 2001; and Hicks & Nettles, [Dynamic software updating](https://doi.org/10.1145/1108970.1108971), TOPLAS 27(6), 2005.
- Stoyle 2005: Stoyle et al., [Mutatis Mutandis: Safe and Predictable Dynamic Software Updating](https://doi.org/10.1145/1040305.1040321), POPL 2005.
- Neamtiu et al., [Practical Dynamic Software Updating for C (Ginseng)](https://doi.org/10.1145/1133255.1133991), PLDI 2006.
- Hayden 2012a: Hayden et al., [Evaluating Dynamic Software Update Safety Using Efficient Systematic Testing](https://doi.org/10.1109/TSE.2011.101), IEEE TSE 38(6), 2012.
- Hayden 2012b: Hayden et al., [Specifying and Verifying the Correctness of Dynamic Software Updates](https://doi.org/10.1007/978-3-642-27705-4_22), VSTTE 2012.
- Hayden 2012c: Hayden et al., [Kitsune: Efficient, General-Purpose Dynamic Software Updating for C](https://doi.org/10.1145/2384616.2384635), OOPSLA 2012.
- Armstrong 2003: Armstrong, *Making reliable distributed systems in the presence of software errors*, PhD thesis, KTH, 2003; and the OTP [Appup Cookbook](https://www.erlang.org/doc/system/appup_cookbook).
- van der Aalst 2001: van der Aalst, [Exterminating the dynamic change bug](https://doi.org/10.1023/A:1011409408711), Information Systems Frontiers 3(3), 2001.
- Casati 1998: Casati et al., [Workflow Evolution](https://doi.org/10.1016/S0169-023X(97)00033-5), Data & Knowledge Engineering 24(3), 1998.
- Rinderle 2004: Rinderle, Reichert & Dadam, [Correctness criteria for dynamic changes in workflow systems: a survey](https://doi.org/10.1016/j.datak.2004.01.002), DKE 50(1), 2004.
- Song 2019: Song, Ma & Jacobsen, [Instance Migration Validity for Dynamic Evolution of Data-Aware Processes](https://doi.org/10.1109/TSE.2018.2802925), IEEE TSE 45(8), 2019.

**Persistence and saved runs**
- Atkinson 1995: Atkinson & Morrison, [Orthogonally Persistent Object Systems](https://doi.org/10.1007/BF01231642), VLDB Journal 4(3), 1995.
- Queinnec 2000: Queinnec, The Influence of Browsers on Evaluators, or, Continuations to Program Web Servers, ICFP 2000.
- Queinnec 2004: Queinnec, [Continuations and Web Servers](https://doi.org/10.1007/s10990-004-4866-z), Higher-Order and Symbolic Computation 17(4), 2004.
- Liskov 1988: Liskov, [Distributed Programming in Argus](https://doi.org/10.1145/42392.42399), CACM 31(3), 1988.

**Incidents** (the full list of 23, with the problem each fits, is in THOUGHT_EXPERIMENTS.md)
- SEC, [Knight Capital order](https://www.sec.gov/news/press-release/2013-222), 2013.
- Bank of England PRA, [RBS, NatWest and Ulster Bank final notice](https://www.bankofengland.co.uk/-/media/boe/files/prudential-regulation/enforcement-notice/en201114.pdf), 2014.
- AWS, [Summary of the DynamoDB service disruption in us-east-1](https://aws.amazon.com/message/101925/), October 2025.
- Temporal community forum: [corrupted history after a database migration](https://community.temporal.io/t/a-sub-process-with-workflow-sleep-encountered-non-deterministic-error-after-cassandra-server-migration/7131); [no timeout after a signal failed to decode](https://community.temporal.io/t/no-workflow-timeout-when-signal-deserialization-error-happens/7154).
- [hermes-agent #49201](https://github.com/NousResearch/hermes-agent/issues/49201) (reboot loop on resume), 2026; [openai-agents-js #701](https://github.com/openai/openai-agents-js/issues/701) (history written twice), 2025.
- Square developer forum, [duplicate payments from new keys per retry](https://developer.squareup.com/forums/t/idempotency-issue-causing-duplicate-payment-attempts-through-the-square-payments-api-integration/27006), 2026.
- Atlassian, [Post-incident review, April 2022 outage](https://www.atlassian.com/engineering/post-incident-review-april-2022-outage).
- Secondary reports: Santander duplicate payments ([Irish Times](https://www.irishtimes.com/business/financial-services/santander-races-to-retrieve-130m-wrongly-paid-out-to-customers-in-britain-1.4766143), 2021); Revolut US refunds ([Irish Times](https://www.irishtimes.com/business/2023/07/10/revoluts-us-payment-flaws-allowed-thieves-to-steal-182m), 2023); Uber Eats India ([Orosz](https://threadreaderapp.com/thread/1502947315279187979)); Gemini CLI ([AI Incident Database](https://incidentdatabase.ai/cite/1178), 2025); Replit ([Fortune](https://fortune.com/2025/07/23/ai-coding-tool-replit-wiped-database-called-it-a-catastrophic-failure/), 2025).

**Untrusted input**
- Debenedetti 2025: Debenedetti et al., [Defeating Prompt Injections by Design (CaMeL)](https://arxiv.org/abs/2503.18813), arXiv preprint, 2025.
- FIDES 2025: [Securing AI Agents with Information-Flow Control (FIDES)](https://arxiv.org/abs/2505.23643), Microsoft Research, arXiv 2025.
