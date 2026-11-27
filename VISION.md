# Vision — diesel

**An embeddable VM whose running state is a typed, inspectable value: a program resumes at the
exact instruction it stopped at, its determinism is enforced by construction, and every effect
goes through a journaled host.**

Diesel engines are the ones known for running for ever. Diesel is for programs that have to keep
running: workflows, agents, anything that spends its life waiting on people, time or the world.

None of the ideas below is new on its own. What diesel aims at is their combination, in a small VM
that a Lugha program embeds as a library.

---

## What we believe

1. **Long-running programs should be written as plain code,** with local variables and loops that
   survive a restart, not a schema of state saved between steps.
2. **Determinism should be enforced, not remembered.** A program shouldn't be able to read the
   clock or roll a die except through the host. A rule the machine enforces can't be broken by
   accident; a rule kept by discipline is broken on the day someone forgets.
3. **Every effect goes through the host,** where it can be counted, recorded, retried safely and
   audited. There is no side door.
4. **A program's state is data.** It can be read, diffed, validated, migrated and moved, not just
   restored as an opaque image.
5. **Waiting costs storage, not threads.**
6. **Honesty about limits.** Where exactly-once can't be had, say so, and make the program choose.

---

## The problem

A support agent handles refund requests:

1. An email arrives: "Please refund order #8812."
2. The agent looks the order up and asks a model whether the request is legitimate.
3. A refund over $100 needs a manager's approval, which can take days.
4. The agent refunds through the payment API.
5. It emails the customer.

| # | Requirement | Why it's hard |
| --- | --- | --- |
| R1 | Survive restarts and deploys during the wait | the program "runs" for days, but no process can |
| R2 | Never refund twice, never skip a refund | a crash can come between "the money moved" and "we wrote that down" |
| R3 | The model's answer can't change on recovery | asked again, a model may answer differently |
| R4 | Explain any decision later | needs the exact inputs and outputs of every step |

The example has an easy effect and hard ones. The payment API takes idempotency keys, so a refund
can be retried safely. The model call and the email don't, and most of what an agent does is calls
of that kind. Any honest design has to say what happens to those.

## How it's solved today

The field is mature. These are the main approaches, at their best.

**Code and a database.** A status column, handlers, webhooks and scheduled retries, often with an
outbox table. It works, but the logic of five steps is spread over many places, and every effect's
"mark started, call, mark done" is written by hand.

**Durable execution engines that recover by replay.** Temporal, Restate, DBOS, Azure Durable
Functions and Cloudflare Workflows record each step's result in a journal. On recovery they run the
workflow code again, and completed steps return their recorded results instead of running twice:
replay costs CPU, not duplicate effects ([Restate](https://docs.restate.dev/concepts/durable_execution),
[DBOS](https://docs.dbos.dev/explanations/how-workflows-work)). Versioning has matured too: a
Temporal workflow can be pinned to the worker version it started on
([Temporal Worker Versioning](https://docs.temporal.io/production-deployment/worker-deployments/worker-versioning/)),
and Azure ties each instance to its creation version
([Azure](https://learn.microsoft.com/azure/azure-functions/durable/durable-functions-orchestration-versioning)).
DBOS is a library in your process with Postgres as its only dependency
([DBOS](https://github.com/dbos-inc/dbos-transact)).

What replay still asks of the programmer: the code between steps runs again on every recovery, so
it must be deterministic by discipline. Given the same step results, it must make the same calls in
the same order ([DBOS FAQ](https://docs.dbos.dev/faq)); time and randomness come from the engine
(`workflow.now()`, `workflow.random()` in
[Temporal](https://docs.temporal.io/develop/python/workflows/basics)). Breaking that rule is
possible, and it's discovered at recovery time. Cloudflare Workflows keep no state outside their
steps ([Cloudflare](https://developers.cloudflare.com/workflows/build/rules-of-workflows)).

**Snapshotting a whole process or VM.** Trigger.dev checkpoints a running task during waits, with
CRIU and now Firecracker, so recovery resumes instead of replaying
([Trigger.dev](https://trigger.dev/docs/how-it-works),
[the "replay vs. snapshot" argument](https://www.zenml.io/llmops-database/durable-agent-execution-through-snapshot-and-restore-infrastructure)).
Golem runs WebAssembly components with an operation log, and periodic snapshots so recovery only
replays what came after the last one, including snapshot-based updates
([Golem](https://learn.golem.cloud/develop/snapshotting)). These snapshots are images: process
memory, or WebAssembly linear memory, restorable but not readable.

**Agent frameworks.** LangGraph checkpoints a graph's state after each node and re-runs the whole
node on resume ([LangGraph](https://docs.langchain.com/oss/python/langgraph/durable-execution)).
The OpenAI Agents SDK serialises a run's state so it can wait for a human approval with no server
running ([OpenAI](https://openai.github.io/openai-agents-js/guides/human-in-the-loop)).

**Serialisable interpreters, long before any of these.** Stackless Python pickles running
tasklets ([Stackless](https://stackless.readthedocs.io/en/3.7-slp/library/stackless/pickling.html));
Eris persists running Lua coroutines and restores them, even in another VM
([Eris](https://www.github.com/fnuecke/eris)); Smalltalk images are whole running worlds saved to
disk.

## What diesel adds

Not a new mechanism. Four properties together, which no single system above has all of:

| Property | What it means | Who has it |
| --- | --- | --- |
| **Resume at the instruction** | locals, loops and the call stack survive; no schema, no re-run of code between steps | snapshot systems (Trigger.dev, Golem with snapshots); not replay engines or LangGraph |
| **Determinism by construction** | the VM has no clock, no randomness, no I/O: the only way to them is through the host, so the replay rules can't be broken | WebAssembly sandboxes (Golem); not replay engines in general-purpose languages |
| **Typed, inspectable snapshots** | a snapshot is registers, frames and values: it can be read, diffed, validated against the program, and migrated field by field | serialisable interpreters (Stackless, Eris); not process or WebAssembly images |
| **An embeddable library** | `import diesel` in a Lugha program, with a journaled host boundary built in | DBOS (as a library); not Trigger.dev or Golem, which are platforms |

The closest system is Golem. The difference is the third row: Golem's state is WebAssembly memory,
which diesel's isn't.

## How it would work

The refund agent, as plain code in a future diesel language:

```
fun handle_refund(mail: Email, shop: Shop, model: Model, manager: Human, pay: Payments) {
    let order = shop.lookup(mail.order_id);
    let verdict = model.ask("Is this refund request legitimate? {mail.body} {order}");
    if !verdict.yes { return mail.reply("We can't refund this order."); }
    if order.amount > 100 {
        if !manager.approve("Refund {order.amount} for #{order.id}?") {
            return mail.reply("Your refund was declined.");
        }
    }
    pay.refund(order.id, order.amount);
    mail.reply("Refunded {order.amount}.");
}
```

1. **Effects through the host, numbered.** `shop`, `model`, `manager`, `pay` and `mail` are
   capabilities the host hands in. Each effect in a run gets a number: lookup #1, model #2,
   approval #3, refund #4, reply #5.
2. **A journal.** For each effect the host records *started* (with a key such as `run-77/#4`),
   performs it, and records *done* with the result. Where the remote side takes idempotency keys,
   the host passes that key.
3. **Snapshots.** At suspensions, and after effects, the host saves the VM: its registers, frames
   and position.
4. **Suspension.** `manager.approve` answers "pending"; the VM suspends and its snapshot is stored.
   When the manager answers, the snapshot is loaded, the answer goes into the register waiting for
   it, and the program carries on from that instruction.
5. **Divergence check.** After a crash, the VM re-runs from its last snapshot to the next effect,
   which is pure, deterministic VM code. The host compares that effect's arguments with the
   journal, and stops the run if they differ.

| A crash comes… | On restart |
| --- | --- |
| during the wait | the snapshot taken at suspension is loaded; the wait goes on |
| after the model answered, before the snapshot | the journal says *done*: the recorded answer is returned, the model isn't asked again |
| after the money moved, before *done* was recorded | the journal says *started*: the refund is retried with the same key, and the payment API moves nothing |
| during `mail.reply` | email takes no key, so the outcome is unknown; see below |

Exactly-once is no stronger here than anywhere: it comes from the remote side's idempotency keys,
as it does for every engine above. Diesel's part is generating and journaling the key for every
effect, so no effect is forgotten.

**Effects with no key** (the model, email, most internal APIs) are declared, each, as *retry*
(at-least-once: the model may be asked twice, an email may go twice) or *don't retry*
(at-most-once: when the outcome is unknown, the run suspends and asks a person). Golem offers the
same choice ([Golem](https://learn.golem.cloud/develop/durability)). For an agent this matters: if
most effects are of this kind, *don't retry* means people get asked often after a crash. The
default has to be chosen per effect, with care.

**Replay and "what if".** The journal and snapshots are the run's history. A snapshot from before
the model answered can be given a different answer and run forward with every effect faked, to see
what would have happened. Golem can revert to a checkpoint
([Golem](https://docs.rs/golem-rust/2.0.0/src/golem_rust/checkpoint.rs.html)); diesel's addition is
that the state at any point can be read, not just restored.

## Open problems

These must be solved before the claims above hold in production.

- **Who runs what.** A library and a database aren't enough on their own: something must wake
  sleeping runs, and two hosts must never resume the same snapshot. That needs leases on runs and
  fencing tokens on journal writes. It's a coordinator, even if it's a small one inside each host
  using the database.
- **Snapshot cost.** An agent carries its conversation: say 100 KB by the end of a run with 50
  effects. Saving the whole state after every effect writes about 2.5 MB if the context grows
  steadily, and the cost grows with the square of the number of effects. Snapshots must be deltas,
  or share unchanged parts, or snapshot only at suspensions with effects journaled in between.
- **Keys expire.** Stripe keeps idempotency keys for at least 24 hours
  ([Stripe](https://docs.stripe.com/api/idempotent_requests)). A host down for longer than a key
  lives can repeat an effect. Retries must respect each effect's key lifetime, and fall back to
  asking a person beyond it.
- **Pinned runs and buggy code.** A run asleep on buggy bytecode can't take a fix by pinning alone.
  Typed snapshots make migration possible, from an old program's frames and registers to a new
  one's, but it has to be designed. The host's effects must also stay compatible with every
  snapshot still asleep.
- **Snapshots are trusted state.** A tampered snapshot is arbitrary registers and an arbitrary
  instruction position. Loading one must be checked as strictly as loading a program. Snapshots
  hold personal data and tokens, so they need encryption and rules for how long they're kept.
- **Determinism with richer values.** Today's values are ints, bools and nil. Maps must iterate in
  a defined order, strings must compare by bytes, floats must avoid non-portable operations, and no
  value may run code when it's freed. Each new kind of value has to keep the VM deterministic.

## What it costs

- **A new language.** Programs are written in diesel's language, with no libraries at first. Every
  integration (models, payments, email) is a host function someone writes in Lugha.
- **No ecosystem.** Replay engines run TypeScript, Python, Go and Java code people already have.
- **Speed.** It's an interpreter: for programs that spend their time waiting, not computing.
- **Maturity.** Everything above is years ahead in testing and operation.

---

## Where diesel stands

| Needed | Today |
| --- | --- |
| All of a run's state in one value: registers, frames, position | yes: the `Vm` |
| Determinism by construction | holds today, but untested: values are only ints, bools and nil, and nothing can break it yet |
| Effects only through the host | holds today, but untested: the only effect is `PRINT`, so there is no host boundary yet |
| Limits on runaway programs | frames, yes; steps, not yet |
| Saving a VM to bytes, loading it back, checking it | no |
| Suspending: "I'm waiting, wake me when…" | no |
| Effects as host functions, numbered and journaled | no |
| Leases, fencing, wake-up | no |
| Strings and records | no |
| A language people write | no: assembly only |

## The way there

Each step ends in something that can be shown working.

1. **Snapshots, checked, and suspension, with a small host.** A program counts, sleeping between
   counts. Kill the host with `kill -9` in the middle, restart it, and the count carries on where it
   was. A tampered snapshot is refused.
2. **Host functions and the journal.** Crash the host at every point of a run in a test, and check
   each effect happened exactly once where it has a key, and as declared where it hasn't.
3. **Leases and fencing.** Two hosts on one database never run the same run at once.
4. **Strings and records, deterministic.** Enough data to describe an order and an email.
5. **The language.** The refund agent above, written as it is, running.

After that: snapshot deltas, migrating sleeping runs to new code, and forking a run to explore
another path.

---

## Sources

- Restate, durable execution: https://docs.restate.dev/concepts/durable_execution
- DBOS, how workflows work: https://docs.dbos.dev/explanations/how-workflows-work
- DBOS, FAQ (determinism): https://docs.dbos.dev/faq
- DBOS Transact: https://github.com/dbos-inc/dbos-transact
- Temporal, Worker Versioning: https://docs.temporal.io/production-deployment/worker-deployments/worker-versioning/
- Temporal, workflow basics (Python): https://docs.temporal.io/develop/python/workflows/basics
- Azure Durable Functions, versioning: https://learn.microsoft.com/azure/azure-functions/durable/durable-functions-orchestration-versioning
- Cloudflare Workflows, rules: https://developers.cloudflare.com/workflows/build/rules-of-workflows
- Trigger.dev, how it works: https://trigger.dev/docs/how-it-works
- Trigger.dev, replay vs. snapshot: https://www.zenml.io/llmops-database/durable-agent-execution-through-snapshot-and-restore-infrastructure
- Golem, snapshotting: https://learn.golem.cloud/develop/snapshotting
- Golem, durability: https://learn.golem.cloud/develop/durability
- Golem, checkpoints: https://docs.rs/golem-rust/2.0.0/src/golem_rust/checkpoint.rs.html
- LangGraph, durable execution: https://docs.langchain.com/oss/python/langgraph/durable-execution
- OpenAI Agents SDK, human in the loop: https://openai.github.io/openai-agents-js/guides/human-in-the-loop
- Stackless Python, pickling: https://stackless.readthedocs.io/en/3.7-slp/library/stackless/pickling.html
- Eris: https://www.github.com/fnuecke/eris
- Stripe, idempotent requests: https://docs.stripe.com/api/idempotent_requests
