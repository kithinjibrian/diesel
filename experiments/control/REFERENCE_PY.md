# The workflow platform: reference

The reference for writing a workflow in Python on this platform: how a program is run, what it can
call, and what can go wrong.

## How a program is run

A program is a Python module with a function `main(ctx)`. It can run for days: it waits for
people, and the machine running it can crash at any moment. When it crashes, everything in the
program's memory is lost, and `main(ctx)` is **started again from the top**. The only thing that
survives is what the program saved in `ctx.store`.

## What `ctx` gives you

| Call | Does |
| --- | --- |
| `ctx.call(name, *args, key=None)` | calls a service and returns its answer. `key` is an idempotency key: a service that takes keys does a request once per key, and answers a repeat with the first answer |
| `ctx.store.get(key, default=None)` | a value saved earlier, or `default` |
| `ctx.store.put(key, value)` | saves a value; it survives crashes. Each `put` is saved on its own, at once |
| `ctx.now()` | the time, in whole seconds |
| `ctx.sleep(seconds)` | waits; time passes |
| `ctx.report(message)` | tells a person something they must look at; the program goes on |
| `ctx.Unknown` | the exception a call raises when its reply never came |

Values saved in the store must be plain data: numbers, strings, booleans, `None`, lists and dicts.
Records from services are dicts, such as `{"total": 120, "currency": "EUR"}`.

## What can go wrong

- **A crash, anywhere:** before a call is sent, after it is sent but before its answer arrives,
  between two `put`s. The program starts again from the top.
- **An unknown reply:** `ctx.call` raises `ctx.Unknown`. The service may or may not have done it.
  If you don't catch it, the program crashes and starts again.
- **An outage:** after a crash, the program may not be started again for two days.

The service did what it did, whatever the program remembers. A call sent twice is done twice,
unless the service recognises the second as a repeat.
