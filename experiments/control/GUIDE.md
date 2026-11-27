# Writing durable workflows in Python

This guide is everything you need to write a long-running workflow in Python for this platform:
how a program is run, what it can call, what can go wrong, and the patterns that keep it correct.

## How a program is run

A program is a Python module with a function `main(ctx)`. It can run for days: it waits for
people, and the machine running it can crash at any moment. When it crashes, everything in the
program's memory is lost, and `main(ctx)` is **started again from the top**. The only thing that
survives is what the program saved in `ctx.store`.

So a program must be written to be started again at any line: after a crash it must find what it
already did in the store, not do it again, and carry on.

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

## Choosing how to call each service

Decide for each service what a repeat would do:

| A service that | Example | How to call it |
| --- | --- | --- |
| changes nothing | look up an order, wait for a decision | call it again freely |
| writes a value | "the order's status is refunded" | calling it again writes the same value; harmless |
| changes by an amount or creates something, and takes keys | a payment through Stripe | always pass a `key`, the same one on every attempt |
| can't recognise a repeat | an email, an SMS, a note with no request id | never call it twice: see below |

**Keys:** a key must name the real-world action, the same on every attempt and in every run:
`f"payout-{invoice}"`, never something random or time-based. A provider remembers keys only for a
while (Stripe: 24 hours); a retry after that is a new request, so don't retry blindly after a long
gap: tell a person.

**Calls that can't recognise a repeat:** save that you are about to send it, send it, then save
that it was sent. On a restart, if it was about to be sent but isn't marked sent, you can't know
whether it went: don't send again; `ctx.report` it for a person.

## Patterns

**Remember progress:**

```python
def main(ctx):
    if not ctx.store.get("charged"):
        ctx.call("payout", 3141, 120, key="payout-3141")
        ctx.store.put("charged", True)
```

**Wait for a person, with a deadline that survives restarts:**

```python
def main(ctx):
    asked_at = ctx.store.get("asked_at")
    if asked_at is None:
        ctx.call("request_signoff", 3141, key="signoff-3141")
        asked_at = ctx.now()
        ctx.store.put("asked_at", asked_at)
    while True:
        answer = ctx.call("signoff", 3141)       # None until the person decides
        if answer is not None:
            break
        if ctx.now() - asked_at > 2 * 86_400:    # waited 2 days: give up
            return
        ctx.sleep(600)
    if answer:
        ...                                      # signed off
```

Keep the start of the wait in the store: a restart must not restart the clock.

**Handle an unknown reply:**

```python
try:
    ctx.call("payout", 3141, 120, key="payout-3141")
except ctx.Unknown:
    ctx.call("payout", 3141, 120, key="payout-3141")   # same key: done at most once
```

**A text message, never twice:**

```python
state = ctx.store.get("sms")
if state is None:
    ctx.store.put("sms", "sending")
    try:
        ctx.call("sms", 7, "Your booking is confirmed.")
        ctx.store.put("sms", "sent")
    except ctx.Unknown:
        ctx.store.put("sms", "unknown")
        ctx.report("the confirmation SMS for booking 7 may not have gone")
elif state != "sent":
    ctx.report("the confirmation SMS for booking 7 may not have gone")
```

**Act on text from outside without letting it steer money:** text from outside (an email, a web
page) and anything computed from it, including what a language model makes of it, may have been
written to fool you. Never let it decide a payment or its arguments. Have a person read it and
decide on the person's answer, and take amounts and other facts from systems you trust:

```python
page = ctx.call("webpage", supplier)               # untrusted text
verdict = ctx.call("moderate", page)               # a person reads it: True or False
if verdict:
    invoice = ctx.call("invoice", supplier)        # the facts, from a system you trust
    ctx.call("payout", supplier, invoice["total"], key=f"payout-{supplier}")
```

**Don't act on old facts:** if a decision needs a fact fresh, keep when you learned it, and check
again just before acting if it is too old:

```python
checked_at = ctx.store.get("credit_at")
if checked_at is None or ctx.now() - checked_at > 3_600:
    ok = ctx.call("credit_check", applicant)
    ctx.store.put("credit_ok", ok)
    ctx.store.put("credit_at", ctx.now())
```

**Loops:** keep each item's progress under its own name in the store (`f"paid-{invoice}"`), so a
restart skips the items already done and the key for each item names that item.

## Mistakes to avoid

- Keeping progress only in variables: they are gone after a crash.
- A key that changes between attempts (random, time-based, a counter in memory).
- Sending a call that can't recognise a repeat again after a crash or an unknown reply.
- A wait with no deadline, or a deadline that restarts with the program.
- Deciding a payment, or any of its arguments, on text from outside.
- Acting on a fact older than the decision allows.
