# Vision — diesel

**A VM for durable programs that agents write: every rule about effects is enforced by the machine,
the journal is the truth, and a run's state is a typed value that can be read, checked and moved
to new code.**

Diesel engines are the ones known for running for ever. Diesel is for programs that have to keep
running: workflows, agents, anything that spends its life waiting on people, time or the world.

The problem itself is studied, independently of diesel, in DURABILITY.md: what a durable program
is (guarantees G1–G8), 37 problems that break it (P1–P37), and fixes from the language down to the
host. THOUGHT_EXPERIMENTS.md records how that study was tested. This document says what diesel
takes from it.

---

## What we believe

1. **Long-running programs should be written as plain code,** with local variables and loops that
   survive a restart, not a schema of state saved between steps.
2. **Rules that live only in documentation are not enough.** Agents learn the documented rules of
   durable engines: three coding agents asked to build a refund agent kept every one. They break
   the rules nobody documents (what a key covers, what counts as the same effect, what a reply
   means, what an operator's fix re-runs), and all three programs could refund twice. Those rules
   must be enforced by the machine.
3. **What was sent is a fact, like what came back.** Keys, requests, the order of messages, the
   decision to compensate and every repair are recorded once and never recomputed.
4. **The journal is the truth.** Snapshots make recovery fast and replay checks change; both
   answer to the journal.
5. **A run's state is data.** It can be read, diffed, validated and migrated, not just restored as
   an opaque image, and its values say what they mean.
6. **Honesty about limits.** Where exactly-once can't be had, say so, make the program declare
   what happens instead, and tell someone.

---

## The problem

The refund agent from DURABILITY.md: read the order, ask a model whether the request qualifies,
refund up to $50 directly or wait up to three days for a manager, refund, mark the order, email
the customer.

Today's engines handle the mechanics well. What goes wrong is at the edges, and it goes wrong
quietly. From the three agent-written versions (THOUGHT_EXPERIMENTS.md, method 4):

- each scoped its idempotency keys wrongly, one too broad and two too narrow, so a reset, a restart
  or a second request refunds twice, or reports a refund that never happened;
- two read Stripe's replay of a cached 500 as "no money moved";
- one gave up on a two-minute outage after the money moved, silently;
- two used facts read before the three-day wait, so a refund made by hand meanwhile was refunded
  again.

None of these breaks a rule any engine states. Real incidents show the same shapes: Square's new
key per retry, agent frameworks that re-run completed commands on resume, Knight Capital's version
skew (method 2).

## How it's solved today

The field is mature. These are the main approaches, at their best.

**Code and a database.** A status column, handlers, webhooks and scheduled retries, often with an
outbox table. It works, but the logic is spread over many places, and every effect's "mark
started, call, mark done" is written by hand.

**Durable execution engines that recover by replay.** Temporal, Restate, DBOS, Azure Durable
Functions and Cloudflare Workflows record each step's result in a journal and re-run the workflow
code on recovery, returning recorded results ([Restate](https://docs.restate.dev/concepts/durable_execution),
[DBOS](https://docs.dbos.dev/explanations/how-workflows-work)). Versioning has matured: Temporal
can pin a workflow to its worker version
([Temporal](https://docs.temporal.io/production-deployment/worker-deployments/worker-versioning/)),
and DBOS is a library in your process ([DBOS](https://github.com/dbos-inc/dbos-transact)). Their
rules (determinism between steps, I/O only in steps) are documented, and agents follow them; their
semantic rules about effects are left to the programmer.

**Snapshotting a whole process or VM.** Trigger.dev checkpoints running tasks with CRIU and
Firecracker ([Trigger.dev](https://trigger.dev/docs/how-it-works)); Golem runs WebAssembly
components with an operation log and periodic snapshots
([Golem](https://learn.golem.cloud/develop/snapshotting)). These snapshots are images: restorable,
not readable.

**Agent frameworks.** LangGraph checkpoints after each node and re-runs the node on resume
([LangGraph](https://docs.langchain.com/oss/python/langgraph/durable-execution)); the OpenAI
Agents SDK serialises a run so it can wait for a human
([OpenAI](https://openai.github.io/openai-agents-js/guides/human-in-the-loop)). Both have had
resume bugs that repeated effects.

**Serialisable interpreters, long before any of these.** Stackless Python pickles running
tasklets ([Stackless](https://stackless.readthedocs.io/en/3.7-slp/library/stackless/pickling.html)),
Eris persists running Lua coroutines ([Eris](https://www.github.com/fnuecke/eris)), and Smalltalk
images are whole running worlds.

## What diesel adds

Not a new mechanism. Four properties together, which no single system above has all of:

| Property | What it means | Who has it |
| --- | --- | --- |
| **Enforced determinism** | the VM has no clock, randomness or I/O; the only way out is a declared effect, and the loader refuses anything else, whoever produced the bytecode | WebAssembly sandboxes (Golem); not replay engines in general-purpose languages |
| **Effects as checked declarations** | every effect declares its kind, its identity, how its replies map to done / not done / unknown, its undo, its input freshness and the authority it needs; the loader checks the declarations and the runtime enforces them | partly ExoFlow (kinds) and Golem (retry policy); nobody checks identity, replies or authority |
| **Typed, inspectable snapshots as caches of the journal** | a snapshot is frames and typed values: fast to resume, readable, validated on load, and rebuilt from the journal if torn | serialisable interpreters (Stackless, Eris); not process or WebAssembly images |
| **Replay as the deploy check** | every deploy replays each paused run's journal against the new code, comparing each recomputed request with the stored one; runs that replay cleanly move, runs that don't are named | history compliance in workflow research; replay engines do it only at recovery, by surprise |

Two consequences come with them:

- **Deterministic simulation testing.** Because the VM is deterministic and every effect goes
  through the host, a whole run can be simulated in one process: simulated time, injected crashes,
  lost replies, expired keys, approvals racing timeouts, all reproducible from a seed. FoundationDB
  and TigerBeetle test their own systems this way, and Antithesis sells it for any software through
  a deterministic hypervisor. In diesel it would come with every program, as the fast feedback on
  durability bugs that agents writing code lack today.
- **An embeddable library**: `import diesel` in a Lugha program.

The closest system is still Golem. The differences are the second and fourth rows, and that
Golem's state is WebAssembly memory.

## How it would work

The refund agent, as plain code in some language that targets diesel:

```
fun handle_refund(mail: Email, shop: Shop, model: Model, manager: Human, pay: Payments) {
    let order = shop.lookup(mail.order_id);
    let verdict = model.ask("Does this refund request qualify? {mail.body} {order}");
    if !verdict.yes { return mail.reply("We can't refund this order."); }
    if order.amount > 50.usd {
        if !manager.approve("Refund {order.amount} for #{order.id}?") within 3.days {
            return mail.reply("Your refund wasn't approved.");
        }
    }
    pay.refund(order.id, order.amount);
    shop.mark_refunded(order.id);
    mail.reply("Refunded {order.amount}.");
}
```

1. **Effects are declared and checked.** `pay.refund` is an idempotent write that *changes* a
   value, keyed, with no undo; `mail.reply` is irreversible, with a declared policy for doubt;
   `pay.refund`'s replies map Stripe's cached 500 to *unknown*, never to *not done*. The loader
   refuses a program whose effects aren't declared.
2. **Each effect runs in four journaled steps:** record the intent (key and full request), send,
   receive, record the result. Keys come from the run's identity ("refund for order 8812") and the
   effect's sequence number in the journal, or from the effect's own declared identity. Retries
   resend the stored request word for word, within the key's lifetime.
3. **Snapshots** are saved at effects and waits, as caches of the journal.
4. **Suspension.** `manager.approve` waits in the run's inbox, which exists from the run's start;
   the journal decides whether the approval or the timeout came first.
5. **Freshness is checked by the runtime** when the refund's intent is recorded, with the real
   time: a ten-day-old approval sends the run back to the manager.
6. **Deploys replay.** A new version replays each paused run's journal; a run whose past no longer
   fits the new code (it already refunded $400 where the fix computes $40) is named, not resumed.

| A crash comes… | On restart |
| --- | --- |
| during the wait | the last snapshot is loaded; the wait goes on |
| after the model answered, before the result was recorded | the model is asked again: its first answer was never acted on |
| after the refund was sent, before its result was recorded | the stored request is resent with the stored key; the payment API moves nothing |
| after the email intent was recorded | the email is in doubt: not resent, its declared policy applies, someone is told |

Exactly-once comes from the other side's idempotency keys here as everywhere. Diesel's part is
making the keys, requests and replies impossible to get wrong.

## What the VM owns

A first cut, to be decided properly next. The study's layers map onto diesel like this:

| Layer (DURABILITY.md §4) | Who provides it |
| --- | --- |
| L1 language, L2 type system | the languages that target diesel |
| L3 program format and loader | diesel: effect declarations, contracts, durable positions, all checked on load |
| L4 execution engine | diesel: snapshots, effect calls, suspension, determinism |
| L5 runtime | diesel's host library: journal, keys, retries, inbox, leases, freshness |
| L6 host boundary | the services diesel programs call |
| L7 operations | tools built on diesel: inspection, rehearsal, migration, reconciliation |

The rule that decides it: **a guarantee that matters must hold at the lowest layer that can
enforce it**, because the VM can't trust any front end, including an agent emitting bytecode
directly.

## Open problems

The general ones are in DURABILITY.md §8–9. Those that weigh most on diesel:

- **Snapshot cost.** An agent's state grows with its conversation; saving all of it at every
  effect grows with the square of the effects. Snapshots must be deltas, or share unchanged parts.
- **Migrating paused runs.** Replay classifies runs; the mapping of positions and state for runs
  that don't replay cleanly still has to be designed, and in general it is undecidable.
- **Leases and wake-up.** Something must wake sleeping runs, and two hosts must never run the same
  one. That's a small coordinator.
- **Erasure.** Personal data in an immutable journal needs per-person keys that can be deleted.
- **Effects the model writes,** like shell commands, can't be declared ahead and must be
  classified at run time.
- **Determinism with richer values.** Maps, strings and floats must each stay deterministic.

## What it costs

- **A new language.** Programs are written in a language that targets diesel, with no libraries at
  first. Every integration is a host function someone writes in Lugha.
- **No ecosystem.** Replay engines run code people already have.
- **Speed.** It's an interpreter: for programs that spend their time waiting, not computing.
- **Maturity.** Everything above is years ahead in testing and operation.

---

## Where diesel stands

| Needed | Today |
| --- | --- |
| All of a run's state in one value: registers, frames, position | yes: the `Vm` |
| Enforced determinism | holds today, but untested: values are only ints, bools and nil, and nothing can break it yet |
| Effects only through declared host functions | no: the only effect is `PRINT` |
| Limits on runaway programs | frames, yes; steps, not yet |
| Saving a VM to bytes, loading it back, checking it | no |
| Suspending: "I'm waiting, wake me when…" | no |
| The journal, keys, replies, inbox | no |
| Replay against new code | no |
| Deterministic simulation of whole runs | no |
| Leases, fencing, wake-up | no |
| Strings and records | no |
| A language people write | no: assembly only |

## The way there

Each step ends in something that can be shown working. The scenarios in THOUGHT_EXPERIMENTS.md
become its tests.

1. **Snapshots, checked, and suspension, with a small host.** A program counts, sleeping between
   counts. Kill the host with `kill -9`, restart it, and the count carries on. A tampered snapshot
   is refused.
2. **Declared effects and the journal.** Effects declared and checked on load; intents, stored
   keys and requests (credentials kept out), replies mapped. A deterministic simulator crashes the
   host at every point of a run, from a seed, and checks the world, as in the thought experiments'
   section 1.
3. **Replay against new code.** Deploy a changed program; runs that replay cleanly move, and runs
   that don't are named with the step where they diverge.
4. **Inbox, timers, leases and fencing.** Messages before waits, approvals racing timeouts, two
   hosts on one database.
5. **Strings, records and types that carry meaning.** Enough to describe an order, an amount and
   an email, deterministically.
6. **A language.** The refund agent above, running, and written by an agent.

After that: snapshot deltas, migration of runs that don't replay, rehearsal, erasure.

---

## Sources

The study's sources are listed in DURABILITY.md. Those cited here:

- Restate, durable execution: https://docs.restate.dev/concepts/durable_execution
- DBOS, how workflows work: https://docs.dbos.dev/explanations/how-workflows-work
- DBOS Transact: https://github.com/dbos-inc/dbos-transact
- Temporal, Worker Versioning: https://docs.temporal.io/production-deployment/worker-deployments/worker-versioning/
- Trigger.dev, how it works: https://trigger.dev/docs/how-it-works
- Golem, snapshotting: https://learn.golem.cloud/develop/snapshotting
- LangGraph, durable execution: https://docs.langchain.com/oss/python/langgraph/durable-execution
- OpenAI Agents SDK, human in the loop: https://openai.github.io/openai-agents-js/guides/human-in-the-loop
- Stackless Python, pickling: https://stackless.readthedocs.io/en/3.7-slp/library/stackless/pickling.html
- Eris: https://www.github.com/fnuecke/eris
- TigerBeetle, safety and the VOPR simulator: https://docs.tigerbeetle.com/concepts/safety/
- Antithesis, how it works: https://antithesis.com/docs/introduction/how_antithesis_works/
