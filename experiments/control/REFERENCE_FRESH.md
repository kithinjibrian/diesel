# The durable workflow platform, with kinds and freshness: reference

The reference for writing a workflow in Python on this platform: how a workflow is run, what it can
call, and what can go wrong.

## How a workflow is run

A workflow is a Python module with a function `workflow(ctx)`. It can run for days: it waits for
people, and the machine running it can crash at any moment.

The platform keeps a **journal** of everything the workflow has done: each call's result, each
sleep, each reading of the clock, each report. When the machine crashes, the workflow is **started
again from the top**, and the platform **replays** it: every step already in the journal returns
its recorded result at once, without calling the service again, so the workflow takes the same path
and arrives where it was. From there it carries on for real.

So a workflow keeps its state in ordinary variables, and needs no store of its own.

A replay must ask for the same steps in the same order as the first run. The workflow's code must
therefore be deterministic: take time only from `ctx.now()`, and no randomness or reading of files,
the environment or the network except through `ctx.call`. A replay that asks for something other
than what the journal holds fails the workflow.

## What `ctx` gives you

| Call | Does |
| --- | --- |
| `ctx.call(name, *args, kind, key=None, remembers=None, fresh=None)` | calls a service and returns its answer, recorded in the journal. `kind` is required: what the call does to the world (see below). `key` is an idempotency key: a service that takes keys does a request once per key, and answers a repeat with the first answer. `remembers` is how many seconds the service remembers a key, or `"forever"`. `fresh` names the services whose answers must be recent enough (see below) |
| `ctx.now()` | the time, in whole seconds; a replay sees the time the first run saw |
| `ctx.sleep(seconds)` | waits; time passes. A sleep already over isn't waited again on replay |
| `ctx.report(message)` | tells a person something they must look at; the workflow goes on |
| `ctx.STALE` | what a call answers when a service named in its `fresh` answered too long ago; test it with `is` |
| `ctx.IN_DOUBT` | what a call answers when it may or may not have been done (see below); test it with `is` |

Arguments and answers must be plain data: numbers, strings, booleans, `None`, lists and dicts.
Records from services are dicts, such as `{"total": 120, "currency": "EUR"}`.

## Kinds

Every call declares its **kind**: what it does to the world, and so what the platform may do after
a failure. A call without a kind, or with another word, fails the workflow before it is sent.

| Kind | Means | After a failure |
| --- | --- | --- |
| `"read"` | changes nothing | asked again freely |
| `"set"` | writes a value | sent again with the same key; the other side ignores a key it has seen |
| `"change"` | changes by an amount or creates something | sent again with the same key, never without one |
| `"irreversible"` | can't be recognised as a repeat | never sent twice: in doubt, a person is told |

- **Keys:** a `set` or `change` given no `key` is keyed by its place in this run, so a retry
  carries the same key. A `read` sends no key.
- **`remembers`** (sets and changes only): how long the other side remembers a key, in seconds,
  or `"forever"` when it keeps keys for good. Past it, a retry isn't sent, since it could happen
  twice: the call is in doubt instead. **Without `remembers` the lifetime is unknown**, so a retry
  is never sent: the call is in doubt.
- **In doubt:** when a call can't be sent again and its outcome is unknown, the platform tells a
  person, and the call answers `ctx.IN_DOUBT`. The workflow goes on.

## Freshness

A call may say how recent the facts it acts on must be: `fresh={"balance": 600}` means "don't send
this call if the last answer of `balance` is more than 600 seconds old". Each named service's last
answer in this workflow counts, whatever its arguments; a service never answered counts as too old.
Its age is measured from when the answer was recorded in the journal to when the call is decided,
so a replay can't make an old answer look new. A call that can't go answers `ctx.STALE` without
being sent, and the workflow decides what to do, such as asking again.

## What can go wrong

- **A crash, anywhere:** before a call is sent, after it is sent but before its result is recorded,
  between two steps. The workflow is replayed from the top.
- **A lost reply:** the service did it, but no answer came back; the platform retries the call if
  its kind allows, and otherwise the call is in doubt.
- **An outage:** after a crash, the workflow may not be started again for two days.

The service did what it did, whatever the journal holds. A call sent twice is done twice, unless
the service recognises the second as a repeat.
