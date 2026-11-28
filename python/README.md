# diesel-temporal

diesel's rules for Temporal workflows in Python. Every effect a workflow calls is declared once,
saying what it does to the world. The library keys it, and decides from its kind whether a failed
attempt may be sent again. The rules, and the experiments behind them, are in `../RULES.md`.

```python
from datetime import timedelta
from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

REFUND = effect("refund", "change", identity=[0], keys=timedelta(hours=24))  # Stripe: a day
CRM = effect("crm_status", "set", identity=[0], keys="forever")
NOTE = effect("ticket_note", "irreversible")

@workflow.defn
class Refund:
    @workflow.run
    async def run(self) -> None:
        await call(REFUND, 8812, 400)          # sent with key "refund/8812", retried for a day
        await call(CRM, 8812, "refunded")      # key "crm_status/8812", retried until it answers
        try:
            await call(NOTE, 55, "Refunded.")  # sent once; never retried
        except InDoubt as d:
            ...                                # d.effect_name, d.key: a person must check
```

## Declaring an effect

`effect(name, kind, identity=(), keys=None, doubt="ask")`:

| Argument | Means |
| --- | --- |
| `name` | the activity's name |
| `kind` | `"read"` (changes nothing), `"set"` (writes a value), `"change"` (changes by an amount or creates something), `"irreversible"` (can't be recognised as a repeat) |
| `identity` | the argument positions that make two uses the same real-world act; none on a read |
| `keys` | how long the service remembers a key: a `timedelta`, `"forever"`, or `None` when you don't know |
| `doubt` | for an irreversible effect, `"skip"` makes an unknown outcome count as not sent |

A declaration that can't be kept is a `ValueError` naming the effect.

## What `call` does

| Kind | Key (sent as the activity's last argument) | After a failed attempt |
| --- | --- | --- |
| `read` | none | asked again until it answers |
| `set`, `change`, `keys="forever"` | from the identity, else new per use | sent again until it answers |
| `set`, `change`, `keys=timedelta` | likewise | sent again until the lifetime has passed, then `InDoubt` |
| `set`, `change`, `keys=None` | likewise | `InDoubt`: an unknown lifetime is never trusted |
| `irreversible` | none | `InDoubt`, or `Refused("in doubt")` with `doubt="skip"` |

An activity that raises `NotDone(why)` says the service definitely didn't do it. That is never
retried, and `call` returns `Refused(why)`. `call` refuses anything but a declared effect
(`TypeError`), and an identity naming an argument not given (`IndexError`).

## Development

```bash
cd python
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e .
.venv/bin/python -m unittest          # the tests, on Temporal's time-skipping server
uvx ruff format --check .             # formatting
```
