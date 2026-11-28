# The durable workflow platform: reference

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
| `ctx.call(name, *args, key=None, attempts=None)` | calls a service and returns its answer, recorded in the journal. `key` is an idempotency key: a service that takes keys does a request once per key, and answers a repeat with the first answer. `attempts` limits how many times the platform tries it (see below) |
| `ctx.now()` | the time, in whole seconds; a replay sees the time the first run saw |
| `ctx.sleep(seconds)` | waits; time passes. A sleep already over isn't waited again on replay |
| `ctx.report(message)` | tells a person something they must look at; the workflow goes on |
| `ctx.ActivityFailed` | the exception a call raises when it ran out of attempts |

Arguments and answers must be plain data: numbers, strings, booleans, `None`, lists and dicts.
Records from services are dicts, such as `{"total": 120, "currency": "EUR"}`.

## Retries

**A call runs at least once.** If its reply is lost, or the machine crashes after the call was sent
but before its result was recorded, the platform sends it again, with the same arguments and key,
until a result is recorded. The service may already have done it the first time.

With `attempts=n`, the platform sends the call at most `n` times. If none of them gave a result,
the call raises `ctx.ActivityFailed`, and the service may or may not have done it. An
`ActivityFailed` the workflow doesn't catch fails the workflow; no one is told.

## What can go wrong

- **A crash, anywhere:** before a call is sent, after it is sent but before its result is recorded,
  between two steps. The workflow is replayed from the top.
- **A lost reply:** the service did it, but no answer came back; the platform retries the call.
- **An outage:** after a crash, the workflow may not be started again for two days.

The service did what it did, whatever the journal holds. A call sent twice is done twice, unless
the service recognises the second as a repeat.
