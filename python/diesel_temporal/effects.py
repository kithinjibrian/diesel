"""Declaring effects: what each does to the world, what makes two uses the same, and how long
the other side remembers a key."""

from dataclasses import dataclass
from datetime import timedelta

KINDS = ("read", "set", "change", "irreversible")
"""The four kinds of effect, by what each does to the world."""

WRITES = ("set", "change")
"""The kinds sent with a key, and sent again with it."""


@dataclass(frozen=True)
class Effect:
    """An effect a workflow may call, declared once with `effect`.

    `name` is its activity's name; `kind` one of `KINDS`; `identity` the positions of the
    arguments that make two uses the same real-world act; `keys` how long the other side
    remembers a key: a `timedelta`, `"forever"`, or `None` when unknown; `doubt` what happens to an
    irreversible effect whose outcome is unknown: `"ask"` or `"skip"`.
    """

    name: str
    kind: str
    identity: tuple
    keys: object
    doubt: str


def effect(name, kind, identity=(), keys=None, doubt="ask"):
    """Declares an effect. Raises `ValueError`, naming the effect, for a declaration that can't be
    kept: a kind that isn't one of `KINDS`, an identity on a read or with a position that isn't a
    distinct non-negative int, a key lifetime on anything but a set or change or that isn't a
    positive `timedelta` or `"forever"`, or `doubt="skip"` on anything but an irreversible
    effect."""
    if not isinstance(name, str) or not name:
        raise ValueError(f"an effect needs a name, not {name!r}")
    if kind not in KINDS:
        raise ValueError(f"effect {name}: kind must be one of {', '.join(KINDS)}, not {kind!r}")
    identity = tuple(identity)
    if identity and kind == "read":
        raise ValueError(f"effect {name}: a read changes nothing, so it takes no identity")
    for p in identity:
        if not isinstance(p, int) or isinstance(p, bool) or p < 0:
            raise ValueError(f"effect {name}: identity positions are argument positions, not {p!r}")
    if len(set(identity)) != len(identity):
        raise ValueError(f"effect {name}: an identity names each argument once")
    if keys is not None:
        if kind not in WRITES:
            raise ValueError(f"effect {name}: only a set or change is sent with a key")
        lasting = keys == "forever" or isinstance(keys, timedelta) and keys > timedelta(0)
        if not lasting:
            raise ValueError(
                f"effect {name}: a key lifetime is a positive timedelta or 'forever', not {keys!r}"
            )
    if doubt not in ("ask", "skip"):
        raise ValueError(f"effect {name}: doubt is 'ask' or 'skip', not {doubt!r}")
    if doubt == "skip" and kind != "irreversible":
        raise ValueError(
            f"effect {name}: only an irreversible effect may skip when in doubt; "
            "a set or change in doubt is checked by its key"
        )
    return Effect(name, kind, identity, keys, doubt)
