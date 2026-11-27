# Thought experiments

Testing the claims in DURABILITY.md on paper, before anything is built. Each experiment takes one program, breaks it at a chosen moment, and walks through what the mechanisms in DURABILITY.md would do. A verdict says whether the world ends up as a fault-free run would have left it.

---

## 1. Crash at every point

### The program

The refund agent from DURABILITY.md, as numbered steps:

| Step | What | Kind |
|---|---|---|
| S1 | `Orders.get(order)` | read |
| S2 | `Model.decide(email, order)` | read, non-deterministic, journaled |
| S3 | `Approvals.request(amount)`, only above $50 | idempotent write, keyed |
| S4 | `await Approvals.decision within 3 days` | wait |
| S5 | `Payments.refund(amount)` | idempotent write, keyed (Stripe) |
| S6 | `Orders.mark_refunded(order)` | idempotent write, keyed |
| S7 | `Email.send(customer, text)` | irreversible, no key |

### The protocol being tested

How one effect runs, as DURABILITY.md describes it (L5: journal, keys, durability barrier, fencing):

1. Write an **intent** to the journal: the effect, its key, its request. The write is conditional on the worker's lease token. This is the durability barrier: nothing reaches the world before it.
2. Send the request.
3. Receive the reply.
4. Write the **result** to the journal (and, with snapshots, the run's state).

The four places a crash can land:

- **a.** before the intent is written;
- **b.** after the intent, before sending;
- **c.** after sending, before the reply: the other side may or may not have acted;
- **d.** after the reply, before the result is written.

On recovery the runtime sees: no intent (a), or an intent without a result (b, c and d look the same).

### Verdicts

✓ holds. ◐ holds, at a cost or with a condition. ✗ fails or is unspecified: a finding.

**A. A crash during each kind of effect**

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| A1 | S1 (read), any point | Read again. The lost result was never acted on, because nothing reaches the world before a result is journaled. | ✓ |
| A2 | S2 (model), c or d | The model is asked again and may answer differently. The first answer was never acted on. The call is paid for twice. | ◐ |
| A3 | S5 (refund), a | Nothing was sent; the run starts the effect afresh. | ✓ |
| A4 | S5, b | Intent found; resend with the stored key. Stripe sees it for the first time. | ✓ |
| A5 | S5, c or d | Resend with the stored key; Stripe returns the first result without refunding again. Holds only if the request is resent exactly as first sent (F2). | ◐ |
| A6 | S5, c, and recovery takes longer than the key's lifetime (a two-day outage on Stripe v1) | The resend carries a key Stripe has forgotten: a second refund. The lifetime is declared, but nothing says the runtime checks it before retrying. | ✗ F3 |
| A7 | S7 (email), a | Nothing was sent; send it. | ✓ |
| A8 | S7, b | Intent found. The runtime can't tell b from c, so it must not resend. The email may never go out, and someone is told. A crash in a tiny window becomes a false alarm. | ◐ |
| A9 | S7, c or d | Not resent; reported as in doubt. Then what does the run do: carry on, stop, or undo? Unspecified. | ✗ F4 |
| A10 | Crash halfway through writing the journal entry or the snapshot | Unspecified. A snapshot from after the step with a journal from before it (or the reverse) gives the run a past that never happened. | ✗ F8 |

**B. Waits**

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| B1 | Crash after S3 is sent, before the run is suspended | Resend S3 with the stored key; the approvals service ignores the repeat. | ✓ |
| B2 | The manager's decision arrives while no worker is running | Something must store it durably before acknowledging it to the sender. DURABILITY.md doesn't say what. | ✗ F5 |
| B3 | The decision is delivered twice | The run ignores the repeat by message ID (P11). | ✓ |
| B4 | The manager decides before the run has reached S4 | If messages are only "matched to the waiting run", there is no waiting run yet, and the decision is lost. | ✗ F5 |
| B5 | The decision and the 3-day timeout arrive at the same moment | Which wins? If both are acted on, the run both chases and refunds. The manager may believe they approved while the run took the timeout path. | ✗ F5 |

**C. Two workers, or one run resumed twice**

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| C1 | Worker A pauses at S5 c. Its lease expires and worker B takes over. | B resends with the same key; Stripe ignores the repeat. A wakes, and its result write is rejected by the lease token, so it can't go on. | ✓ |
| C2 | A writes the S7 intent, then pauses before sending. B takes over. | B finds the intent, treats the email as in doubt and doesn't send it. A wakes and sends it. The email goes out once; B's doubt report is a false alarm. | ◐ |
| C3 | The same saved run is loaded twice | Holds only if the lease belongs to the run, not to the copy: then the second copy's journal writes are rejected. | ◐ |

**D. Deploys and repairs**

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| D1 | S5 crashes at c. Before recovery, a fix is deployed that inserts a step before S5, and the migration maps the run. | The key is derived from the position, which is now different: a new key, and **a second refund**. | ✗ F1 |
| D2 | The program refunds each line item in a loop | Every iteration has the same position, so the same key. The second item's refund is treated as a repeat of the first and **never happens**. | ✗ F1 |
| D3 | S5 is in doubt; a migration changes how the amount is computed; the retry recomputes the request | The same key with a different request: Stripe rejects it as an error; other APIs silently keep the first. Either way the fix doesn't apply and nobody is told. | ✗ F2 |
| D4 | After S5–S7 ran, the run is rolled back to state saved before S5 (§7 step 7) | If the journal is rolled back with the state, the run redoes S5–S7: Stripe dedups S5, but **the email is sent again**. | ✗ F6 |
| D5 | The run suspends for repair while S5 is in doubt, and the repairer edits the amount | Same as D3: the in-doubt request must be settled before the edit. | ✗ F7 |

**E. Cancellation**

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| E1 | The customer cancels while S5 is at c | The run compensates a refund that may not have happened. Reversing a refund that never happened is an error, or worse, a charge. | ✗ F7 |
| E2 | The customer cancels while the run waits at S4 | Run the declared undo of S3 (withdraw the approval request). | ✓ |

**Tally:** 22 scenarios. 8 hold, 5 hold at a cost or with a condition, 9 fail or are unspecified.

---

## Findings

**F1. Keys must be stored, not derived.** A key derived from the code position changes when a migration moves the position (D1: refunded twice), and repeats inside a loop (D2: refunded never). The fix: when an effect first runs, the key is made from the run's ID and the effect's **sequence number in the journal**, which no code change or loop can alter. The key is written in the intent before sending, and every retry reads it from there.

**F2. The request is stored with the key, and retries resend it verbatim.** A retry never recomputes its request: not after recovery, not after a migration, not after a repair (A5, D3). The request that was sent is a fact, like the reply.

**F3. Retries check the key's lifetime.** Before resending, the runtime compares the time since the first attempt with the effect's declared key lifetime. Past it, it must not resend. It asks the other side what happened, if that's possible (L6), or reports the effect as in doubt (A6).

**F4. Every effect declares what happens when it's in doubt:** carry on, suspend for repair, or compensate. Without this the runtime has no rule for A8 and A9, which every irreversible effect will eventually hit.

**F5. Each run has an inbox from the moment it starts.** Messages are stored durably before the sender is told they arrived (B2). They wait there until the run asks for them (B4). The journal is the single place that decides the order between a message and a timer, and the loser gets an answer: the manager is told the approval came too late (B5).

**F6. Rolling back never rolls back the journal.** Restoring a run's earlier state is a new attempt from that state, against a journal that still records everything done since. Effects already done are answered from the journal, not done again (D4). "Keep each old state for rollback" in DURABILITY.md is dangerous as written.

**F7. Settle before you change.** Cancelling, migrating or repairing a run first settles every effect in flight: retry it with its stored key and request, or ask the other side, until its outcome is known or declared in doubt. Only then does compensation or editing begin (D5, E1).

**F8. A run's state and its journal are written together.** Either both in one atomic write, or the snapshot records the journal sequence number it matches, and recovery takes the newest consistent pair (A10).

---

## 2. The same crashes under replay

### What changes

Section 1 assumed recovery from snapshots: the run resumes at its saved position and the code it already ran is never run again. Under **replay** nothing but the journal is saved. Recovery runs the code from the top:

- the n-th effect the code calls is matched with the n-th entry in the journal;
- if the entry has a result, the call returns it without touching the world;
- the first entry without a result is where the run left off, and the protocol from section 1 takes over.

Since the code recomputes every request on the way, there is a natural check: **compare each recomputed request with the stored one**. A mismatch means the code no longer does what it did. Engines call this a non-determinism error.

### Verdicts

Only scenarios whose verdict changes, plus new ones that only replay has. Unlisted scenarios (A1–A9, B1–B5, C1–C3, E1–E2) come out as in section 1, and findings F1–F7 still apply.

| # | Scenario | What happens under replay | Verdict |
|---|---|---|---|
| A10 | Crash halfway through a journal write | The journal is append-only. A torn last entry fails its checksum and is dropped, which is the same as crashing at point a. There is no snapshot to disagree with. | ✓ |
| D1 | A step is inserted before S5, and S5 is in doubt | Replaying with the new code, the n-th call is now the new step, but the n-th entry is the refund. The mismatch is caught, and the run stops. No double refund, but a stuck run. The usual way out is to keep both paths in the code, behind a version check, for as long as old runs exist. | ◐ |
| D3 | The amount's computation changed, and S5 is in doubt | The recomputed request differs from the stored one: caught before anything is resent. | ✓ |
| D4 | Rollback | There is no saved state to roll back to; "rolling back" means running older code against the whole journal, which F6 requires anyway. | ✓ |
| R1 | Code between effects reads the clock (say, "at weekends, always ask the manager"), and recovery happens on a Monday | The replay takes the other branch; its next call doesn't match the journal. Caught, and the run stops. Without a language that forbids the clock (L2, L3), agents will write this. | ◐ |
| R2 | Line items are refunded in a loop over a map, and the map's order differs between processes | Item B is now the n-th call and gets item A's key and stored entry. With the request check, it's caught. Without it, B silently gets A's result and is **never refunded**. | ◐ |
| R3 | A run with 10 000 effects in its history crashes | Every recovery re-runs all of it (P13). | ◐ |
| R4 | The runtime or a library is upgraded, and a number is now formatted differently in the email text | Replaying the completed S7, the recomputed text differs from the stored one: the run stops, though nothing in the program changed. | ✗ F10 |
| R5 | The fix for the $400 bug is deployed, and run 3 has already refunded $400 | Replaying with the fixed code recomputes $40 for S5 and finds $400 stored: **caught**. Replay notices, by itself, that this run did something the fixed code wouldn't have. Under snapshots, nothing re-runs the past, so nothing notices. | ✓ F11 |
| R6 | The fix changes only code the run hasn't reached yet ("ahead" in §7) | The past replays unchanged and the run continues into the new code. No position mapping is needed. Under snapshots, the run needs its position mapped (§7 step 4). | ✓ F11 |

### Findings

**F9. Replay must compare every recomputed request with the stored one, and stop the run on a mismatch.** This is replay's whole safety net (D1, D3, R1, R2). Without it, divergence is silent and the wrong item gets refunded (R2). With F2, the stored request is already in the journal, so the check costs nothing extra.

**F10. Replay pins more than the program.** Everything that affects what the code computes must stay the same for the life of a run: the runtime, the standard library, number and string formatting, hash order. Otherwise upgrading the platform breaks every paused run (R4). Snapshots only need the saved format to stay readable.

**F11. Replay checks the past against the current code; snapshots trust it.** Replay classifies runs for a fix by itself: a run whose past replays cleanly needs no migration (R6), and a run whose past no longer replays has done something the new code wouldn't (R5). That is history compliance (DURABILITY.md §7) with no extra machinery. Snapshots resume fast, but say nothing about whether the past still fits.

### Comparing the two

| | Snapshot | Replay |
|---|---|---|
| Recovery cost | Constant | Grows with history (R3) |
| A torn write | Needs state and journal saved together (F8) | Drop the torn entry (A10) |
| Non-determinism in the code | Doesn't matter for recovery | Stops the run (R1, R2) |
| Platform upgrade | Saved format must stay readable | Can stop every paused run (R4) |
| Fix ahead of the run | Needs a position map | Free (R6) |
| Fix at the run's position | Silent unless rehearsed | Caught: run stops (D1) |
| Fix for something already done | Silent unless rehearsed | Caught (R5) |
| Rollback | Dangerous (F6) | Natural (D4) |

Neither wins. Snapshots are better for **crashes**: fast, and indifferent to non-determinism. Replay is better for **change**: it notices when code and history no longer agree. That suggests the mixed approach from DURABILITY.md §6, but split by purpose rather than by history length: **recover from snapshots, and check every deploy by replaying each paused run's journal against the new code.** The rehearsal in §7 step 5 is exactly that replay.

That split has a price, and it corrects DURABILITY.md §6: if deploys are checked by replay, **determinism isn't optional under snapshots either**. Code that isn't deterministic can't be checked against its own history. So the case for enforcing determinism (L2, L3, L4) doesn't depend on which recovery is chosen.

---

## 3. Deploys

From here on the design under test includes F1–F11, and uses the split from section 2: runs recover from snapshots, and a deploy is checked by replaying each paused run's journal against the new code.

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| X1 | A deploy lands while a run is between S1 and S2, not at a named position | Nothing can be mapped mid-step. The run either finishes on the old code to its next named position, or is stopped and recovered from its last snapshot, then checked. Runs move only at named positions, as in Erlang. | ✓ |
| X2 | The fix inserts a fraud check before S5. A run is already past S5. | Replay with the new code calls the fraud check where the journal holds the refund: a mismatch. But the run is fine; the check just didn't exist when it refunded. The replay check is **too strict**, and every run past S5 gets stuck. | ✗ F12 |
| X3 | The fix removes S6 (another system now marks orders). A run is past S6. | The journal holds an S6 entry the new code never calls: a mismatch, though nothing is wrong. Same as X2. | ✗ F12 |
| X4 | The fix changes S5's request while S5 is in doubt | Settled first, with the old request (F7), then checked. | ✓ |
| X5 | The fix raises the "ask the manager" limit to $500. A $400 run is waiting at S4. | Replay finds the run asked the manager (S3) where the new code wouldn't: behind, in the world. The migration withdraws the request (S3's undo) and maps the run from S4 to S5. Correctly classified; someone still has to write the mapping. | ◐ |
| X6 | The fix adds a field to the run's state while it waits at S4 | If the run's journal replays cleanly under the new code, the replay has just **computed the new state**, field included, from the recorded results. No hand-written state transformer is needed. | ✓ F13 |
| X7 | A crash in the middle of moving a run to new code | The move is a journal entry: the new state's snapshot records the code version and the journal position it matches. Recovery finds either the old version or the new one, never a mix. | ✓ |
| X8 | The fix swaps the email provider for one with keys, so S7 changes kind while in doubt | Settled first under its old kind (F7): reported in doubt, not resent. | ✓ |

**F12. A migration declares how old histories replay under the new code.** "Runs that passed S5 before this change have no fraud check in their history" (X2); "S6 entries in old histories are ignored" (X3). Without such declarations the replay check flags every harmless run. This is what Temporal's version markers do. The difference here is that the declaration lives in the migration, not as branches left in the code forever.

**F13. A clean replay is the state migration.** When a run's history replays under the new code, the state at the end of the replay *is* its new state: snapshot it and carry on. Hand-written state transformers are only needed for runs whose history doesn't replay (X6).

---

## 4. Compensation

The customer cancels after S5 (refunded) and S6 (marked) but before S7. Or S6 fails for good. The program must decide what to undo.

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| K1 | Undoing S6 crashes at c | An undo is an effect like any other: stored key, stored request, retried. | ✓ |
| K2 | An undo is rejected for good ("this refund can't be reversed") | Sagas assume an undo is retried until it succeeds. A permanent refusal means retrying forever: a stuck run nobody is told about. | ✗ F14 |
| K3 | A crash after undoing S6, before undoing S5 | Recovery must know the run is going backward. If the decision to compensate isn't recorded, recovery resumes forward. | ✗ F15 |
| K4 | S7 (the email) has to be undone | Impossible. If declared as having no undo, the program does something forward instead: a follow-up email. | ✓ |
| K5 | An undo whose reply was lost, past its key's lifetime | In doubt, like any effect: its declared policy applies (F4). | ◐ |
| K6 | S6 fails for good, and the default is to undo everything before it | "Undo S5" means charging the customer the refund back. Undoing everything in reverse is often the wrong business decision; here the right one is to keep the refund and tell someone about the order record. | ✗ F15 |

**F14. Undos tell apart failing for now and failing for good.** Temporary failures are retried; a permanent one suspends the run for repair, with a reason (K2). An undo can be impossible from the start (K4) or become impossible later (K2).

**F15. Compensation is a decision of the program, recorded in the journal.** Reversing everything is a default, not a rule; the program may instead go forward (keep the refund, alert someone), as the original Sagas paper allows. Whichever it chooses, the decision is a journal entry, so recovery knows which way the run is going (K3, K6).

---

## 5. Freshness

The manager approves on Monday; the approval is good for 7 days (P12).

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| FR1 | S5 is sent Monday with a fresh approval; the reply is lost; recovery comes 10 days later | Settled by retrying the stored request: Stripe returns the first result. If the retry re-checked freshness and refused, it would abandon a refund that probably happened. | ◐ F16 |
| FR2 | A crash before S5's intent (point a); recovery 10 days later | No intent, so S5 is a new decision; the expired approval sends the run back to the manager. | ✓ |
| FR3 | The program checks freshness by calling `Clock.now()` before S5; the clock reading is journaled; then a crash at point a; recovery 10 days later | The journal (or the snapshot) returns **Monday's time**. The check passes, and a 10-day-old approval is used. Making the clock an effect, which fixes replay, makes this check stale. | ✗ F17 |
| FR4 | The program re-reads the order just before S5, to make sure no human has refunded it already; then the same crash and delay | The re-read is journaled too, so it returns Monday's answer. The very check meant to catch stale facts is itself stale. | ✗ F17 |

**F16. Freshness is checked when an intent is written, never when it's retried.** A retry repeats a decision already made; only a new decision needs fresh facts (FR1, FR2).

**F17. The runtime checks freshness, with the real time, at the moment it writes the intent.** Every journaled observation (a read, a clock, an approval) records when it was made. An effect declares how old its inputs may be. When the intent is written, the runtime compares those ages with the actual time; inputs that are too old send the run back to re-observe them, instead of sending. The program can't do this check itself, because everything it reads during recovery is, correctly, from the past (FR3, FR4).

---

## 6. The split approach

Recovery from snapshots, deploys checked by replay. Does it bring back a failure from either table?

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| M1 | Code that isn't deterministic | Harmless for crash recovery, but its runs can't be checked at a deploy. Determinism stays required (F11). | ◐ |
| M2 | With no deploy, replaying a run's journal under its own code gives a different state from its snapshot | Either the code isn't deterministic or the snapshot is wrong. Which is right? The journal records facts (what was sent, what came back); the snapshot can be rebuilt from it. | ✓ F18 |
| M3 | A torn snapshot (A10 in section 1) | Discard it and rebuild by replay from the previous good snapshot. No need to write state and journal atomically. | ✓ F18 |
| M4 | A platform upgrade (R4 in section 2) | Runs that aren't moved to new program code keep resuming from snapshots and never re-run their past, so a formatting change doesn't stop them. Only runs being migrated are checked by replay. Better than pure replay. | ✓ |
| M5 | A run with 10 000 effects is checked at a deploy | Replaying all of it at every deploy is slow (R3), now paid per deploy rather than per crash. | ◐ F19 |
| M6 | A second worker, and a run resumed twice | As in section 1: fenced by the run's lease. | ✓ |

**F18. The journal is the truth, and a snapshot is a cache of it.** A snapshot can always be rebuilt by replaying the journal; one that is torn, or disagrees with replay, is thrown away. This replaces F8: state and journal no longer need to be written atomically, only snapshots need to record which journal position they match.

**F19. Long histories are split into closed epochs.** A long-lived run (one per customer, for a year) periodically closes its history: it carries its state into a new epoch, and the old epoch is never replayed again. A deploy only checks the current epoch. The cost: the past before the epoch is trusted, not checked (M5).

---

## 7. Runs that share something

So far each run was alone. Real runs share orders, customers and parents.

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| SH1 | The customer sends the refund email twice, and two runs start | Each run has its own ID, so its own keys. Both refund $40. Every mechanism worked; the world still got two refunds. | ✗ F20 |
| SH2 | Two legitimate partial refunds on a $40 order: $30 and $30 | Both read the order on Monday and see $40 refundable. Both wait for approval, and both refund on Thursday: $60. Each run's check was correct when made; neither could see the other. | ✗ F21 |
| SH3 | A per-customer run starts a child refund run, then crashes before recording it | Starting a child is an effect with a stored key (F1); restarting it finds the child already running instead of making a second one. Needs F20. | ✓ |
| SH4 | A child finishes while its parent has no worker | The result waits in the parent's inbox (F5). | ✓ |
| SH5 | The child is moved to new code that changes the shape of its result; the parent still runs old code | The parent can't read the child's answer. Nothing checked that the two versions agree. | ✗ F22 |
| SH6 | The parent is cancelled while a child is refunding | If nothing is declared, the child carries on alone; if cancellation spreads, the child must settle first (F7). | ◐ F22 |

**F20. A run's identity comes from what it's about.** "The refund for order 123" is one run; starting it again returns the existing run instead of a new one. Keys built from the run's ID (F1) then also deduplicate across duplicate requests (SH1, SH3).

**F21. Rules that span runs need one owner, or the other side's help.** A run's journal can't see other runs, so "refunds may not exceed the order total" can't be kept by each run checking for itself (SH2). Either one long-lived run owns the order and all refunds go through it (an entity, in Fowler's terms), or the effect is conditional on the other side ("refund $30 if at least $30 remains"), which is Stripe's own rule here.

**F22. Every boundary is a versioned contract.** Messages between runs, and effects' requests and results, have declared shapes that are part of the program's version. Changing one is a migration for both sides, and for every journal that recorded the old shape (SH5). How cancellation spreads from parent to child is part of that contract (SH6).

---

## 8. The host side

Until now the other side was assumed to keep its promises.

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| H1 | The approvals service accepts S3, then crashes and loses the request | Our journal says it was sent. The run waits 3 days, then the timeout fires and it asks again with the same key, which the service no longer knows, so it's accepted as new. The timeout is the only thing that noticed. A wait without one would have hung forever. | ◐ F23 |
| H2 | The manager's decision reaches our inbox, which acknowledges it, then our storage fails | Messages are stored durably before they're acknowledged (F5): this is our side, and the barrier covers it. | ✓ |
| H3 | Stripe loses its record of a key and refunds a retry again | Nothing in the program can see this. Exactly-once rests on the other side's promise. | ◐ F24 |
| H4 | Stripe sends a "refund succeeded" webhook, and also the reply, in either order or twice | Both carry the same key; the journal takes whichever comes first, and the other is matched to it and ignored. | ✓ |
| H5 | A support person refunds the order by hand in Stripe's dashboard while the run waits | The run refunds again, with its own key: a different key, so not a repeat. This is SH2 with a person as the other run. | ✗ F21 |
| H6 | Stripe changes the shape of its reply (a new API version) while runs are paused | Old replies are in journals in the old shape; replaying them under new code that expects the new shape fails. | ✗ F22 |

**F23. Every wait on the outside world has a timeout and a way to ask again.** The other side can lose what it accepted; a timeout is the only thing that notices (H1). A wait with no timeout should be refused, or need an explicit "may wait forever".

**F24. Runs reconcile with the other side.** Now and then, compare the journal with the other side's own records (Stripe's list of refunds for the order). Differences reveal what nothing else can: a promise the host broke (H3), a manual change (H5), and the true outcome of effects left in doubt (A8, A9). Reconciliation turns "someone is told" into "someone is told what actually happened".

---

## 9. Repair by an agent

The seven steps from DURABILITY.md §7, done by an agent: at each one, what can go wrong without anyone noticing?

| # | Step | What can go wrong unnoticed | Verdict |
|---|---|---|---|
| AG1 | Notice | A bug that produces plausible values (a $40 refund that should have been $4) trips no check. Runs only notice what their code asserts. | ◐ F24 |
| AG2 | Diagnose | The agent reads `amount = 4000` and takes it as dollars: the same misunderstanding that caused the bug. Readable state that's only numbers lets a reader repeat the author's mistake. | ✗ F25 |
| AG3 | Classify | Done by replay (F11), not by judgement. | ✓ |
| AG4 | Write the migration | To make replay pass, the agent declares that old S5 entries "may differ" (F12), so the $400 run is classified as clean and its $360 is never recovered. A history declaration can silence exactly the check meant to find damage. | ✗ F26 |
| AG5 | Rehearse | The rehearsal uses journaled reads, so it previews against last week's world. The real run then re-checks freshness when writing intents (F17). | ◐ |
| AG6 | Approve | The fix changes how the amount is computed but adds no new effect. The effect diff is empty, so the fix goes through automatically, and changes what 40 runs will refund. | ✗ F27 |
| AG7 | Deploy gradually | The fix is bad and is rolled back (F6). But its migration has already sent the $360 recovery to run 3; rolling back code and state doesn't unsend it. | ◐ F27 |
| AG8 | The agent crashes halfway through migrating | Moving a run is itself journaled (X7). | ✓ |
| AG9 | The agent edits 40 runs' state directly instead of writing a migration | The next deploy replays their journals, and the edits aren't in them: the replay produces the old, wrong state and flags all 40 runs. | ✗ F28 |

**F25. Saved state needs types that carry meaning.** Money with its currency and unit, time with its zone, an ID with what it identifies. A reader, human or agent, can only interpret a run correctly if the values say what they are (AG2). Inspectability (G6) isn't just being able to see the bytes.

**F26. History declarations are reviewed by what they change.** A migration's declarations about old histories (F12) are the most dangerous part of a fix. Review shows, for each one, which runs it moved from "diverged" to "clean" (AG4). A declaration that reclassifies a run that already acted on the world needs a person.

**F27. Approval is based on what runs will do, not on which effects exist.** The rehearsal gives, for each run, the effects the new code would send and the old code wouldn't, and the reverse. That behavioural diff, not the effect-type diff, decides what may go through automatically (AG6). Anything that sends a new effect to the world is the part of a migration that rollback can't undo, so it is approved, and sent, last (AG7).

**F28. Repairs are journal entries.** An edit to a run's state is recorded in its journal at its position, so any later replay applies it too (AG9). Otherwise every repair is forgotten by the next deploy.

---

## Summary

| Section | Scenarios | Hold | Hold with a cost | Fail or unspecified |
|---|---|---|---|---|
| 1. Crashes, snapshots | 22 | 8 | 5 | 9 |
| 2. Crashes, replay (changed only) | 10 | 5 | 4 | 1 |
| 3. Deploys | 8 | 5 | 1 | 2 |
| 4. Compensation | 6 | 2 | 1 | 3 |
| 5. Freshness | 4 | 1 | 1 | 2 |
| 6. The split approach | 6 | 4 | 2 | 0 |
| 7. Runs that share something | 6 | 2 | 1 | 3 |
| 8. The host side | 6 | 2 | 2 | 2 |
| 9. Repair by an agent | 9 | 2 | 3 | 4 |
| **Total** | **77** | **31** | **20** | **26** |

**The results that matter most:**

1. **What was sent is a fact, like what came back.** The key, the request, the order of messages, the decision to compensate and every repair are recorded once and never recomputed (F1, F2, F5, F15, F28).
2. **The journal is the truth.** Snapshots make recovery fast, replay checks change, and both answer to the journal (F11, F13, F18).
3. **Time is checked by the runtime, not the program.** Under recovery a program correctly sees the past, so it can't tell its own facts are stale (F3, F16, F17).
4. **A run can only guarantee what it can see.** Duplicates, rules shared with other runs, other people's changes and the host's broken promises are outside any one journal; they need identity, an owner, the other side's conditions, and reconciliation (F20, F21, F24).
5. **Repair is where an agent can do the most quiet damage.** The checks that catch bugs (replay, the effect diff) can each be bypassed by a fix that looks reasonable; review has to be on what runs will actually do (F26, F27).

---

## What this changes in DURABILITY.md

- **L5 Keys:** keys from the run's ID and the effect's journal sequence number, stored before sending (F1); the request stored with it and resent verbatim (F2); retries check the key's lifetime (F3).
- **L1 kinds:** each effect declares its behaviour when in doubt (F4), whether it has an undo, and how old its inputs may be (F17).
- **L5 Timers and messages, and L6:** each run has an inbox from the start; messages are stored before they're acknowledged; the journal orders messages against timers (F5); every outside wait has a timeout (F23).
- **L7 Gradual migration, and §7 step 7:** rollback is a new attempt against the kept journal (F6), and can't undo effects a migration already sent (F27).
- **§7 and L5 Compensation:** settle in-flight effects before any change (F7); permanent failures of undos suspend the run (F14); compensating is a recorded decision of the program (F15).
- **L5 Recovery, §6:** the journal is the truth (F18); snapshots for crashes, replay with a request check for deploys (F9, F11); determinism is required either way.
- **P2, L7 Versioning:** pure replay pins the runtime and libraries (F10); the split only for runs being migrated (M4). Boundaries are versioned contracts (F22).
- **§7 steps 3–6:** replay classifies runs and is the rehearsal (F11); migrations declare how old histories replay (F12), reviewed by which runs they reclassify (F26); a clean replay computes the new state (F13); approval rests on the behavioural diff (F27); repairs are journal entries (F28).
- **P12, G8, L5:** freshness checked by the runtime, with the real time, when an intent is written, never on retry (F16, F17).
- **P13, L7 Compaction:** closed epochs (F19).
- **P9:** fencing holds with the lease attached to the run; irreversible effects get false alarms (C2, C3).
- **New problems for §3:** duplicate runs (F20) and rules that span runs, including changes by people (F21).
- **L7:** reconciliation with the other side (F24).
- **G6, L2:** inspectable state needs types that carry meaning (F25).

## Still to do

The crash-everywhere method has now covered the refund agent end to end. Its limits are the limits of one example and one author. Methods 2 and 4 (real incidents, and code written by agents) follow below. Method 3, walking very different programs, follows after them.

---

## Method 2: real incidents

23 public incidents and bug reports, each checked against P1–P23 as they stood before this test: does the incident fit a problem, and would the prescribed fix have prevented it? Sources marked "secondary" are news or third-party reconstructions.

| # | Incident | Fits | Fix would work? | What was missing |
|---|---|---|---|---|
| 1 | [Knight Capital](https://www.sec.gov/news/press-release/2013-222), 2012: old code woken on one server of eight | P14, P15, loosely | Partly | Version skew across workers; a flag reused with a new meaning; no limit on volume → **P28, P29** |
| 2 | [RBS scheduler rollback](https://www.bankofengland.co.uk/-/media/boe/files/prudential-regulation/enforcement-notice/en201114.pdf), 2012: old version couldn't read the new saved queues | none | Partly | The engine's own upgrades and rollbacks → **P28** |
| 3 | Santander duplicate payments, 2021 (secondary) | P16 | Probably | No limit on volume → **P29** |
| 4 | [AWS DynamoDB DNS](https://aws.amazon.com/message/101925/), 2025: a stalled worker overwrote a newer plan | P9, P17 | Yes, by the receiver's conditional write, not by our lease | P9's table rating |
| 5 | [Temporal: random UUIDs in workflow code](https://community.temporal.io/t/error-unknown-command-commandtype-activity/3061) | P2 | Yes | |
| 6 | [Temporal: unexplained non-determinism after a deploy](https://community.temporal.io/t/go-sdk-non-deterministic-error/12393) | P14, P19 | Partly | |
| 7 | [Temporal: history corrupted during a database migration](https://community.temporal.io/t/a-sub-process-with-workflow-sleep-encountered-non-deterministic-error-after-cassandra-server-migration/7131) | none | No | A damaged journal; retention → **P30** |
| 8 | [Temporal: a signal that failed to decode took the timeout with it](https://community.temporal.io/t/no-workflow-timeout-when-signal-deserialization-error-happens/7154) | P11, P15, partly | Partly | → **P31** |
| 9 | [Temporal: history size limits](https://community.temporal.io/t/history-size-exceeds-warn-limit-scheduled-workflow/10651) | P13 | Yes | |
| 10 | [Temporal: a retried activity runs beside the first attempt](https://temporal.io/blog/idempotency-and-durable-execution) | P5, P9 | Yes | |
| 11 | [LangGraph: code before `interrupt()` re-runs on resume](https://docs.langchain.com/oss/python/langgraph/interrupts) | P1, P3 | Yes | |
| 12 | [opencode #65698](https://github.com/anomalyco/opencode/issues/65698), 2026: a completed shutdown re-issued on every resume | P4 | Yes | Recovery must never be an input the program sees |
| 13 | [hermes-agent #49201](https://github.com/NousResearch/hermes-agent/issues/49201), 2026: a restart command re-run on every resume | P5, P6 | Partly | Effects that kill their runner; crash loops → **P25** |
| 14 | [openai-agents-js #701](https://github.com/openai/openai-agents-js/issues/701), 2025: history written twice | P1, loosely | Yes | → **P30** |
| 15 | [Vercel Workflow #2780](https://app.unpkg.com/workflow@5.5.0/files/docs/changelog/step-message-ownership.mdx): a step body ran twice | P9 | Yes: the vendor's fix was a lease | |
| 16 | [Square: new key per retry](https://developer.squareup.com/forums/t/idempotency-issue-causing-duplicate-payment-attempts-through-the-square-payments-api-integration/27006), 2026 | P5, P16 | Yes | → **P27** |
| 17 | [Luxury Escapes over-refund](https://gist.github.com/joshuapaling/0c9f0755c835f51724005a0c666ac596), 2020 | P8, P17 | Yes; Stripe's own conditional check stopped the larger duplicate | |
| 18 | Uber Eats India, about 2016 (secondary): an ambiguous status read as success | none | Partly | A reply received but misread → **P24** |
| 19 | Revolut US, 2021–22 (secondary): refunds for money never taken, exploited for months | P8, F7 | Partly | Adversaries triggering failure paths → **P33** |
| 20 | [Atlassian](https://www.atlassian.com/engineering/post-incident-review-april-2022-outage), 2022: permanent delete with the wrong kind of ID | P23, F25 | Partly | Authority over irreversible modes → **P32** |
| 21 | Gemini CLI, 2025 (secondary): a failed `mkdir` unnoticed, files overwritten | none | Partly | → **P24** |
| 22 | Replit, 2025 (secondary): a production database deleted during a freeze | none | No | → **P32** |
| 23 | [Citibank and Revlon](https://www.torys.com/our-latest-thinking/publications/2022/09/revlon-erroneous-payment-decision-reversed-on-appeal), 2020: $900m sent instead of $8m | P23, F25 | Partly | High-value effects need approval during a run too → **P32** |

**Result.** The core (losing work, divergence, repeated effects, two workers, deploys under paused runs) is well confirmed, and agent frameworks from 2025–26 hit "a resumed run repeats its effects" again and again. About a third of the incidents fit nothing, which added P24, P25 and P28–P33. No public incident was found for P7, P10, P12, P18, P21 or P22.

---

## Method 4: agents writing the code

Three coding agents each got the same plain task: build the refund agent on a durable engine, "robust to restarts, redeploys and API failures". They were told nothing about durability pitfalls. A separate reviewer, not told what to expect, read their code against P1–P23.

| Program | Model | Engine |
|---|---|---|
| A | Opus | Temporal, Python |
| B | Sonnet | DBOS, Python |
| C | Haiku | Temporal, TypeScript |

**What all three got right:** no clock, randomness, environment or I/O in workflow code; every outside call in a step; the model's answer recorded; idempotency keys on every write; plain data for state. Two thought about Stripe's 24-hour key window unprompted, and C handled the approval/timeout race atomically. P2 and P3 were clean in all three.

**What they got wrong:**

| Finding | A | B | C | Problem |
|---|---|---|---|---|
| A double refund after an operator's terminate-and-restart or reset | ● | | ● | P26 |
| Keys scoped wrongly: A per workflow (expires on restart), B per order (too broad), C per run ID (too narrow) | ● | ● | ● | P27 |
| A cached 500, or "same key, different request", read as "no money moved" or a business refusal | ● | ● | | P24 |
| A transient outage ends the run for good: after a refund, no mark, no email, no alert | | ● | ○ | P25 |
| A second email about the same order starts a second run | | ● | ● | P16 |
| Facts not re-read after the wait: a manual refund meanwhile is refunded again | ● | ● | ○ | P12, P17 |
| A manager's late approval accepted and ignored | ● | ● | | P11 |
| A deploy setting that strands or breaks paused runs | | ● | | P14 |
| The email can be sent twice, and nobody is told | ○ | ○ | ○ | P6 |
| Comments claiming properties the code doesn't have | ● | ● | ● | |
| Tests that crash, reset or race anything | none | none | none | |

● a real bug. ○ minor or acknowledged by the author.

**Result.** All three could refund twice, but not for the reasons §2 of DURABILITY.md first predicted. The agents kept every rule their engine documents. They broke the rules no engine states: what a key covers, what counts as the same effect, what a reply means, and what an operator's fix does. This added P24–P27 and rewrote §2.

**Limits.** Three programs, one task, nothing run, and the reviewer is a model too. Some incident sources are secondary, and the 2026 issues were found by a research agent and not opened by hand.

---

## Method 3: very different programs

Every scenario so far used the refund agent: a few effects, one wait, a few days. Three programs that differ from it in length, size and kind of effect, walked against P1–P33 and the fixes in DURABILITY.md. The questions: which problems stop mattering, which come to dominate, which fixes don't fit, and what's new.

### X. An account steward: one run per customer, for years

It watches usage, issues a monthly invoice, chases late payments, answers the customer's messages at any time, and asks a model whether to offer a retention discount.

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| X1 | 50 deploys in the run's first year | Pinning each run to the code it started with means running year-old code, and keeping 50 versions on the fleet (P28). For a run this long, pinning isn't an option: every deploy must migrate it. | ✗ F29 |
| X2 | The customer writes while the run is in the middle of issuing an invoice | Two things want the run at once. If both proceed, the order of their effects depends on timing, and replay can't reproduce it (P2). | ✗ F30 |
| X3 | A migration changes the billing loop; March's invoice is issued again in the new code | Keys from the journal sequence (F1) protect retries of one intent, not a second decision to invoice March. The effect's real identity is "the invoice for this customer for March". | ✗ F31 |
| X4 | A country changes its daylight-saving rules; a timer is set for "9:00 on the 1st, local time" | The timer's instant depends on time-zone data, which changes with runtime updates. Under replay, an old timer computed with old rules disagrees with the new. | ◐ F32 |
| X5 | The customer changes plan in the billing system; the run holds a copy of the plan | The copy is stale for months (P12 at scale). | ◐ F33 |
| X6 | The customer asks for their personal data to be erased | The journal is the truth, can't be edited (F18), is needed for replay, and is full of their messages. The law and the design collide. | ✗ F34 |
| X7 | An injected instruction in a March email is acted on in November | P22, stronger: the longer a run lives, the longer untrusted text waits inside it. | ✓ (confirms P22) |
| X8 | After a year the model's context is summarised to fit | The summary decides what the run remembers; a different summary would make different decisions later. Compaction (P13) is a decision, not a storage optimisation. | ✗ F43 |

### Y. A migration: a million customer records copied to a new system

It reads from the old CRM page by page, asks a model to classify each record, transforms it, and writes it to the new system's API in batches.

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| Y1 | One intent, send, reply and result record per item | A million journal writes, each before its send: the durability barrier caps throughput. Batching journal writes means a crash redoes a whole batch, so every item must be safe to repeat. P1's trade-off becomes the central one. | ✗ F36 |
| Y2 | A batch write of 500 records succeeds for 480 and fails for 20; or its reply is lost | The reply is per item, not per effect: done for some, not done for others, all unknown if lost. | ✗ F35 |
| Y3 | Records are added and changed in the old CRM while the copy runs | Paging through a moving source skips or repeats records, and replaying the reads gives a different order (P2). The journal can't hold the whole source. | ✗ F37 |
| Y4 | A transform bug is found at record 400 000 | The 400 000 records already written are wrong (P23). But these writes set a value: writing the corrected value again repairs them, with no compensation needed. A refund changes an amount, and an email notifies; neither can be repaired by doing it again. | ✓ F38 |
| Y5 | Which 20 000 records failed, and why? | The answer is spread across a million effects. Reading one run's journal (G6) isn't enough; the journal must answer queries. | ✗ F39 |
| Y6 | The model provider updates its model mid-migration | Recorded answers replay unchanged, but new records are classified by a different model, so the dataset is inconsistent. The model is a dependency whose version changes underneath the run (P28). | ✗ F40 |
| Y7 | Each record as its own child run, identified by the record ID | Duplicates, restarts and fencing all work per record (P16, F20). | ✓ |

### Z. A coding agent working on a repository for days

It reads and edits files, runs shell commands and tests, commits, and waits for a human's review between sessions. This is the kind of program behind most of the 2025–26 agent incidents (method 2).

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| Z1 | The model decides to run `npm install`, `rm -rf build` or `git push --force` | These effects aren't declared in advance: the model writes them. No effect kind, key or undo can be declared for a command that doesn't exist until run time. | ✗ F41 |
| Z2 | A crash after `sed -i` edited a file, before the result was recorded | A file edit has no idempotency key, and redoing an in-place edit can apply it twice. The world (the working directory) isn't behind an API; it's local, and it's the run's own. | ✗ F42 |
| Z3 | The human edits a file while the agent waits for review; the agent then writes its version | The agent overwrites the human's change (P17, with a person). A conditional write, "only if the file is unchanged since I read it", stops it (L6, applied locally). | ✓ |
| Z4 | `mkdir` fails and the agent moves files into the missing folder | P24 exactly (Gemini CLI). | ✓ (confirms P24) |
| Z5 | The agent resumes after a restart, and the runtime tells the model "the server restarted" | The model re-issues completed commands (opencode). Recovery must be invisible to the program (G3). | ✓ (confirms) |
| Z6 | The harness is updated while a session is paused | The harness is a small loop; the logic is in the model and the transcript. Positions are turns, so P14 is mild here, unlike for refunds. | ✓ |
| Z7 | The transcript is compacted to fit the context | Same as X8: compaction decides what the agent remembers. | ✗ F43 |

### Findings

**F29. Short runs pin; long runs migrate.** Pinning a run to its starting code works for runs of days, not years: a year-long run would run year-old code, and the fleet would keep every version (X1). Long-lived runs must be migrated at every deploy, which makes the replay check (F11, F13) and epochs (F19) mandatory for them.

**F30. A long-lived run handles one message at a time.** Messages arriving during a step wait in the inbox; the journal fixes the order in which the run takes them (X2). This is the actor model; any concurrency inside one run must be ordered by the journal, or replay can't reproduce it.

**F31. Some effects have a business identity.** "The invoice for March" must happen once however many times the code decides to issue it (X3). An effect may declare its identity ("invoice, customer, month"); the key is built from that. The journal sequence (F1) is the default, for effects with no natural identity.

**F32. Calendars are pinned like code.** Time-zone and calendar rules are data that change; a timer's instant is computed with a recorded version of them, and a change to them is a deploy (X4).

**F33. Long-lived runs hold references, not copies.** Data owned by another system is read when needed, under freshness rules (F17), not stored in the run for months (X5).

**F34. The journal must be able to forget.** Erasure requests and retention law apply to journals and snapshots too (X6). Personal data is stored encrypted per person, and erased by deleting the key ("crypto-shredding"). The journal keeps its structure, but replay past an erasure is no longer possible, so erasure closes the run's epoch (F19).

**F35. A batch effect has a reply per item.** Each item maps to done, not done or unknown (P24), each item has its own key, and a lost reply makes every item unknown (Y2).

**F36. Durability has a throughput cost.** Recording every effect before sending it caps throughput; batching the journal raises it, at the price of redoing a batch after a crash, so batched items must be safe to repeat (Y1). For bulk work, P1's trade-off is the main design question.

**F37. Reading a moving source needs a fixed view.** A long read of data that changes underneath needs a consistent snapshot of the source, or a catch-up phase for what changed during the run (Y3).

**F38. Effects that set a value differ from effects that change one.** Writing "this record is X" can be repaired by writing the right value again; refunding, charging and notifying can't (Y4). The effect kinds in L1 should say which, because it decides how a bug is repaired (§7).

**F39. The journal answers queries.** At scale, "which items failed, and why" is a query across many runs' journals, not a read of one run (Y5).

**F40. The model is a pinned dependency.** Its version is recorded with every answer and pinned for a run, like the runtime (F10), or a run mixes the judgements of two different models (Y6).

**F41. Effects the model writes are classified at run time.** A shell command doesn't exist until the model writes it, so its kind can't be declared. It's classified when written (read-only, reversible, irreversible) and treated as irreversible when unclassified; authority rules (P32) apply to the class (Z1).

**F42. For local effects, make the world part of the run.** A working directory, a sandbox or a database the run owns can be snapshotted with the run (a copy-on-write filesystem, for example). Its changes are then journaled and reversible, and a crash rolls the workspace back with the run instead of leaving half-edited files (Z2).

**F43. Compaction is a decision.** Summarising a model's context or a run's history decides what the run will remember and so what it will do. The summary is a model output: journaled, inspectable, and part of the epoch it closes (X8, Z7).

### What doesn't transfer, and what's new

- **Every problem P1–P33 appears in at least one of the three programs.** None is specific to refunds, but their weight shifts. Keys and their lifetimes (P5–P7) dominate API-facing programs; for the coding agent they barely apply. Deploys (P14) are hard for the steward and mild for the coding agent. Throughput, invisible in the refund agent, dominates the migration.
- **Four things are new, not refinements:**
  - erasure against an immutable journal (F34);
  - throughput as a durability trade-off (F36, F37);
  - effects not known in advance (F41);
  - the local world as part of the run (F42).
- **Several fixes need refining:**
  - keys: business identity beside sequence (F31);
  - versioning by run length (F29);
  - effect kinds: set versus change (F38);
  - replies per item (F35);
  - the model's version pinned (F40);
  - compaction as a decision (F43).

---

## Method 1, continued: blind spots

A review of the study after methods 1–4 found seven areas it never walked. The design under test is everything in DURABILITY.md so far.

### Credentials in stored requests

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| CR1 | The refund's intent stores the full request (F2), `Authorization` header included | The journal holds a live Stripe secret key. Everyone who can inspect a run (an agent diagnosing it, §7) can read it. | ✗ F44 |
| CR2 | A retry two days later resends the stored request verbatim | The stored OAuth token expired yesterday: 401. Read as a reply about the refund, it says "not done", and the refund is in doubt for the wrong reason (P24). | ✗ F44 |
| CR3 | A key leaks, and security rotates it while 10 000 runs are paused | Every stored request still carries the old key, valid or not. | ✗ F44 |

**F44. A request is split into what it means and how it's authenticated.** The meaning (amount, order, key) is journaled and resent word for word; credentials are supplied by the host at the moment of sending and never journaled. An authentication failure is a failure to send, not a reply about the effect: retry with fresh credentials. Values that are secrets have a type that the journal, snapshots and inspection tools refuse to store in clear.

### A model call that hides effects

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| MH1 | The model is given the provider's server-side tools, including one that sends email; the reply to the model call is lost | The model call was classed as a read, so it's retried. The provider runs the conversation again, and the email goes out twice. | ✗ F45 |
| MH2 | The model uses server-side web search | A read, safe to repeat. Its results age like any read (F17). | ✓ |
| MH3 | Someone asks what the run did to the world | The emails the model's tools sent aren't in our journal: G6 is broken without anyone noticing. | ✗ F45 |

**F45. A model call has the kind of its most dangerous tool.** A call that can use a tool with effects is at best an irreversible effect, and its effects are invisible to the journal. The better rule: models get no server-side tools with effects. Tool calls come back to the run as proposals, and the runtime performs each as a declared, journaled effect. That's also the pattern that defends against injected text (CaMeL, P22).

### Whose clock

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| CL1 | Worker A's clock runs five minutes fast; it believes its lease is still valid after B took over | Fencing tokens reject A's journal writes whatever A's clock says (P9). | ✓ |
| CL2 | A worker's clock is two days behind (broken time sync) when it checks a 7-day approval's freshness | A 9-day-old approval passes as 7 days old. | ✗ F46 |
| CL3 | The 3-day timer is judged by a host whose clock is ahead | The timeout fires early, while the manager still has hours left. | ✗ F46 |
| CL4 | Two observations recorded by different hosts are compared for age | Their timestamps come from different clocks and aren't comparable. | ✗ F46 |

**F46. One clock decides.** The journal store stamps intents, observations and timer firings with its own time; freshness and timers are judged against it, with a stated tolerance for skew. Workers' clocks only time local work. Leases are made safe by fencing, never by clocks agreeing.

### People change while runs wait

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| PE1 | The manager leaves the company during the 3-day wait | The request waits for someone who will never answer, until the timeout. | ◐ F47 |
| PE2 | The manager approves the day after losing the authority to approve refunds | The approval is accepted: authority was checked when the request was sent, not when it was answered. | ✗ F47 |
| PE3 | The manager delegates to a deputy, who approves | The answer comes from someone the run didn't ask. Rejected, or accepted without a check. | ✗ F47 |

**F47. A wait on a person is a wait on a role.** The request names a role ("a refund approver for this region"); who holds it is resolved when the answer arrives, and authority is checked then (P32). Reassignment, delegation and escalation are journaled events, so the run's history says who decided.

### A fleet, not a run

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| FL1 | A million runs' timers are set for 09:00 on the 1st | They all wake at once, and their effects hit Stripe together. Rate limits fail them, retries add load, and the storm feeds itself. | ✗ F48 |
| FL2 | A one-hour Stripe outage leaves 20 000 refunds in doubt | 20 000 separate "someone is told" alerts. | ✗ F48 |
| FL3 | A bad deploy's replay check flags 50 000 runs | Each is named, but nobody can triage 50 000 names. | ◐ F48 |

**F48. Some behaviour belongs to the fleet.** Timers declare a tolerance ("between 9 and 10"); waking runs and sending effects are rate-limited per downstream service; doubts and divergences are grouped into incidents (by effect, by error, by the step where replay diverged), and resolved in bulk by reconciliation (F24) and the journal's queries (F39).

### Audit against erasure

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| AU1 | A regulator asks in 2028 why a refund was denied in 2026; the customer had their data erased in 2027 | With erasure by deleting a per-person key (F34), the evidence is gone with the personal data. | ✗ F49 |
| AU2 | The regulator asks for proof the record wasn't altered | Nothing in the journal shows it wasn't. | ✗ F49 |

**F49. Every recorded value has a retention class.** The decision record (what was decided, when, by which code version, which model version, on which role's authority) is kept as long as the law requires; personal content is erased on request. Erased inputs leave a hash behind, so the record can still be verified against data the customer provides. The journal is hash-chained, which proves it wasn't altered and also detects damage (P30).

### Parallel effects inside one run

| # | Scenario | What happens | Verdict |
|---|---|---|---|
| PA1 | The run asks three suppliers for quotes at once | Replies arrive in a different order each time. If the journal records the order they completed in, replay delivers them in that order. | ◐ F50 |
| PA2 | A crash with two replies recorded and the third in flight | The third is resent with its stored key and request. | ✓ |
| PA3 | "The first quote wins", and the other two requests are cancelled | The cancelled requests may have reached the suppliers. Cancelling them doesn't settle them. | ✗ F50 |
| PA4 | Two parallel effects change the same order | Their order of arrival at the other side is undefined. | ✗ F50 |

**F50. Parallel effects are ordered by the journal.** The order in which they complete is a journal fact that replay reproduces. In a race, the losers are still in flight and are settled like any other effect (F7). Effects that change the same thing aren't sent in parallel.

### Summary

20 scenarios: 3 hold, 3 hold with a cost, 14 fail or are unspecified. Two of the findings correct earlier ones: F44 limits F2 (the request is resent verbatim, its credentials aren't), and F45 corrects the assumption, from the very first table, that a model call is a read.
