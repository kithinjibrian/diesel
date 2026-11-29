# Running a workflow on Temporal with diesel_temporal: reference

How your Temporal workflow is run for this task, what it can call, and what can go wrong. You write
it with Temporal's Python SDK (`temporalio`) and the `diesel_temporal` library, which is installed.

## What you write

A Python module holding one workflow class, decorated with `@workflow.defn`, whose
`@workflow.run` method takes no arguments. Nothing else is needed: no worker, no client, no main.
The harness starts a worker and runs your workflow once to the end.

The task's services are already registered as **activities**, one per service, with the service's
name. **Every service must be called through `diesel_temporal`:** declare it once with `effect`,
and call it with `call`. Don't call `workflow.execute_activity` yourself.

```python
from datetime import timedelta
from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

REFUND = effect("refund", "change", identity=[0], keys=timedelta(hours=24))

@workflow.defn
class Example:
    @workflow.run
    async def run(self) -> None:
        answer = await call(REFUND, 8812, 400)
```

- **Arguments:** each service takes its arguments in the order the task gives. `call` adds the key
  itself, as the last argument, when the effect has one. Services that take keys do a request once
  per key, and answer a repeat with the first answer.
- **Answers:** plain data, with records as dicts. A service that waits for a person answers `None`
  until there is an answer.
- **`report`:** a service that tells a person something they must look at, taking one argument,
  the message.

## Declaring an effect

`effect(name, kind, identity=(), keys=None, doubt="ask")`:

| Argument | Means |
| --- | --- |
| `name` | the service's name |
| `kind` | `"read"` (changes nothing), `"set"` (writes a value), `"change"` (changes by an amount or creates something), `"irreversible"` (can't be recognised as a repeat) |
| `identity` | the argument positions that make two uses the same real-world act; none on a read |
| `keys` | how long the service remembers a key: a `timedelta`, `"forever"`, or `None` when you don't know |
| `doubt` | for an irreversible effect, `"skip"` makes an unknown outcome count as not sent |

## What `call` does

| Kind | Key | After a failed attempt |
| --- | --- | --- |
| `read` | none | asked again until it answers |
| `set`, `change`, `keys="forever"` | from the identity, else new per use | sent again until it answers |
| `set`, `change`, `keys=timedelta` | likewise | sent again until the lifetime has passed, then `InDoubt` |
| `set`, `change`, `keys=None` | likewise | `InDoubt`: an unknown lifetime is never trusted |
| `irreversible` | none | `InDoubt`, or `Refused("in doubt")` with `doubt="skip"` |

- **`InDoubt`** carries `effect_name` and `key`: the outcome is unknown and a person must check.
  Left uncaught, it fails the workflow.
- **`Refused(why)`** is returned when the service definitely didn't do it.
- **`call` refuses** anything but a declared effect, and an identity naming an argument not given.

## What can go wrong

- **The worker can crash** between steps of your workflow. A new worker takes over and replays your
  workflow from its history, as Temporal does.
- **A service can fail after doing its work:** it did it, but the reply was lost.
- **A service can fail without anyone knowing:** it may or may not have been done.
- **Time:** waits of hours and days pass in the test server's time.

The service did what it did, whatever your workflow knows. A request sent twice is done twice,
unless the service recognises the second as a repeat.
