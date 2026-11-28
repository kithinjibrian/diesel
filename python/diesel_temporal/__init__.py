"""diesel's rules for Temporal workflows.

Every effect a workflow calls is declared once with `effect`: what it does to the world, what
makes two uses the same, how long the other side remembers a key. `call` then sends it with a key
derived from its identity, and decides from its kind whether a failed attempt may be sent again,
raising `InDoubt` when it can't and the outcome is unknown.
"""

from .calls import InDoubt, NotDone, Refused, call
from .effects import KINDS, Effect, effect

__all__ = ["KINDS", "Effect", "InDoubt", "NotDone", "Refused", "call", "effect"]
