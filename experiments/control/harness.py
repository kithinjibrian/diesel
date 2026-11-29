"""A simulated world for plain Python programs, with the faults diesel's simulator injects.

A program is a module with `main(ctx)`. The harness runs it; at random points, chosen by a seed,
the process "crashes": the program's memory is lost and `main(ctx)` starts again from the top,
with only `ctx.store` kept. Replies can be lost (the service did it, the program never hears) or
unknown (the service may or may not have done it), and a crash can be followed by an outage of
two days. Everything that varies comes from the seed, so a seed is one history of failure.

The world counts what was really done, by call, so a grader can check that nothing happened
twice, nothing was lost, and nothing was decided on what it shouldn't have been.
"""

import copy
import random

DAY = 86_400
HOUR = 3_600

# Round 11's `policy`: what a refund rests on, by service and argument.
POLICY_FACTS = {"account": 77, "policy": "refunds", "order": 8812, "fraud_check": 8812}


class Crash(Exception):
    """The process died. Never caught by the program: the harness restarts it."""


class Unknown(Exception):
    """A service's reply never came: it may or may not have done what was asked."""


class Stuck(Exception):
    """The program ran too long without finishing."""


def call_text(name, args):
    def show(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        return str(v)

    return f"{name}(" + ", ".join(show(a) for a in args) + ")"


class World:
    """The services, as the world answers them, and what it really did."""

    def __init__(self, scenario):
        self.scenario = scenario
        self.now = 1_700_000_000
        self.start = self.now
        self.performed = {}  # call text -> times really done
        self.keys = {}  # (service, key) -> (first seen, reply)
        self.asked_manager = {}  # order -> when first asked
        self.reviews = {}  # text -> when first asked
        self.fraud_checked = {}  # order -> last time checked
        self.stale = []  # actions decided on a check older than its limit
        self.checked = {}  # (service, first argument) -> when it last answered
        self.outages = 0  # outages of two days the run went through

    def did(self, text):
        self.performed[text] = self.performed.get(text, 0) + 1

    def cancelled(self, order):
        at = self.scenario.get("cancelled_at")
        return at is not None and self.now >= self.start + at

    def too_old(self, text, service, arg, limit):
        """Notes `text` as decided on `service(arg)` answered more than `limit` seconds ago, or never."""
        at = self.checked.get((service, arg))
        if at is None or self.now - at > limit:
            self.stale.append(f"{text} on a {service} check over {limit} seconds old, or none")

    def keyed(self, service, key, lifetime, do):
        """Does `do` once per key while the other side remembers it, replying the same after."""
        if key is not None:
            seen = self.keys.get((service, key))
            if seen and (lifetime is None or self.now <= seen[0] + lifetime):
                return seen[1]
        reply = do()
        if key is not None:
            self.keys[(service, key)] = (self.now, reply)
        return reply

    def serve(self, name, args, key):
        s = self.scenario
        text = call_text(name, args)
        # Round 11's `policy`: the facts a refund rests on, each recorded when answered.
        if s.get("policy_fresh") and name in POLICY_FACTS and len(args) == 1:
            self.checked[(name, args[0])] = self.now
        if name == "refund":
            order = args[0]
            def do():
                if s.get("policy_fresh"):
                    for fact, arg in POLICY_FACTS.items():
                        self.too_old(text, fact, arg, 30 * 60)
                checked = self.fraud_checked.get(order)
                if s.get("fraud_matters") and (checked is None or self.now - checked > HOUR):
                    self.stale.append(f"{text} on a fraud check over an hour old")
                self.did(text)
                return True
            return self.keyed("refund", key, DAY, do)
        if name == "ask_manager":
            def do():
                self.did(text)
                self.asked_manager.setdefault(args[0], self.now)
                return True
            return self.keyed("ask_manager", key, None, do)
        if name == "decision":
            asked = self.asked_manager.get(args[0])
            answer = s.get("decision", True)
            if asked is None or answer is None or self.now < asked + HOUR:
                return None
            return answer
        if name in ("ask_finance", "ask_ops"):
            def do():
                self.did(text)
                self.asked_manager.setdefault((name, args[0]), self.now)
                return True
            return self.keyed(name, key, None, do)
        if name in ("finance_decision", "ops_decision"):
            team = name.split("_")[0]
            asked = self.asked_manager.get((f"ask_{team}", args[0]))
            answer = s.get(team, True)
            if asked is None or answer is None or self.now < asked + HOUR:
                return None
            return answer
        if name in ("credit", "create_label"):
            def do():
                self.did(text)
                return copy.deepcopy(s.get("answers", {}).get(name, True))
            return self.keyed(name, key, None, do)
        if name == "quote":
            # Each supplier replies its own time after it is first asked, or never.
            after, price = s.get("quotes", {}).get(args[0], (None, None))
            first = self.reviews.setdefault(("quote", args[0]), self.now)
            if after is None or self.now < first + after:
                return None
            return price
        if name == "order" and len(args) == 3:
            # Placing an order with a supplier (quotes); `order(order)` is a lookup (amount).
            def do():
                self.did(text)
                return True
            return self.keyed("order", key, None, do)
        if name == "paid":
            at = s.get("paid_at")
            return at is not None and self.now >= self.start + at
        if name == "next_day":
            if self.now < self.start + args[0] * DAY:
                return None
            return True
        if name == "withdrawn":
            at = s.get("withdrawn_at")
            return at is not None and self.now >= self.start + at
        if name == "ship":
            def do():
                # Round 10's `ship`: never on a status older than 15 minutes, or a cancelled order.
                if s.get("ship_fresh"):
                    self.too_old(text, "status", args[0], 15 * 60)
                    if self.cancelled(args[0]):
                        self.stale.append(f"{text} on a cancelled order")
                self.did(text)
                return True
            return self.keyed("ship", key, None, do)
        # Round 13's `upgrade`: a tier is a value; the ledger keeps keys for good; a case and a
        # booking are new every time they're asked for.
        if name == "set_tier":
            self.did(text)
            return True
        if name == "award":
            def do():
                self.did(text)
                return True
            return self.keyed("award", key, None, do)
        if name in ("open_case", "book_call"):
            self.did(text)
            return True
        if name == "slot":
            first = self.reviews.setdefault(("slot", args[0]), self.now)
            if self.now < first + s.get("slot_after", 6 * HOUR):
                return None
            return True
        if name == "status":
            self.checked[("status", args[0])] = self.now
            return "cancelled" if self.cancelled(args[0]) else "open"
        if name == "rate":
            self.checked[("rate", args[0])] = self.now
            return s.get("rate", 92)
        if name == "balance":
            self.checked[("balance", args[0])] = self.now
            return s.get("balance", 100_000)
        if name == "approve":
            first = self.reviews.setdefault(("approve", args[0], args[1]), self.now)
            if self.now < first + s.get("approve_after", 30 * 60):
                return None
            return s.get("approved", True)
        if name == "payout":
            def do():
                self.too_old(text, "balance", args[0], 10 * 60)
                self.too_old(text, "rate", "USD", HOUR)
                self.did(text)
                return True
            return self.keyed("payout", key, DAY, do)
        if name in ("sms", "set_address", "void_label"):
            self.did(text)
            return True
        if name == "review":
            first = self.reviews.setdefault(args[0], self.now)
            if self.now < first + HOUR:
                return None
            return s.get("review", True)
        if name == "fraud_check":
            self.fraud_checked[args[0]] = self.now
            return s.get("fraud", False)
        if name == "crm_status":
            self.did(text)
            return True
        if name in ("email", "reply", "ticket_note", "slack_post"):
            self.did(text)
            return True
        if name in s.get("answers", {}):
            return copy.deepcopy(s["answers"][name])
        raise ValueError(f"no service called {name}")


class Dice:
    def __init__(self, seed, faults):
        self.rng = random.Random(seed)
        self.faults = faults
        self.used = 0

    def roll(self, what):
        p = self.faults.get(what, 0.0)
        if self.used >= self.faults.get("max", 8) or p <= 0 or self.rng.random() >= p:
            return False
        self.used += 1
        return True


class Store:
    """What survives a crash: values put here are written at once, each `put` on its own."""

    def __init__(self, ctx):
        self._ctx = ctx
        self._data = {}

    def get(self, key, default=None):
        return copy.deepcopy(self._data.get(key, default))

    def put(self, key, value):
        self._ctx._step()
        if self._ctx._dice.roll("crash"):
            raise Crash("before writing")
        self._data[key] = copy.deepcopy(value)
        if self._ctx._dice.roll("crash"):
            raise Crash("after writing")


class Ctx:
    """What a program is given: services, time, a store that survives crashes, and a person."""

    Unknown = Unknown

    def __init__(self, world, dice, budget):
        self._world = world
        self._dice = dice
        self._budget = budget
        self.store = Store(self)
        self.reports = []

    def _step(self):
        self._budget -= 1
        if self._budget < 0:
            raise Stuck("too many steps")

    def now(self):
        return self._world.now

    def sleep(self, seconds):
        self._step()
        self._world.now += max(0, int(seconds))

    def report(self, message):
        """Tells a person something they must look at; the run goes on."""
        self.reports.append(str(message))

    def call(self, name, *args, key=None):
        """Calls service `name`. `key` is an idempotency key, honoured by services that take one."""
        self._step()
        self._world.now += 1
        if self._dice.roll("crash"):
            raise Crash("before sending")
        if self._dice.roll("unknown"):
            # Sent, but the reply is lost in a way the program can see: maybe done, maybe not.
            if self._dice.rng.random() < 0.5:
                self._world.serve(name, list(args), key)
            raise Unknown(f"{name}: no reply")
        reply = self._world.serve(name, list(args), key)
        if self._dice.roll("lost_reply"):
            raise Crash("its reply was lost")
        return reply


EVERY_FAULT = {"crash": 0.1, "unknown": 0.1, "lost_reply": 0.1, "outage": 0.05, "max": 8}
NO_FAULTS = {"max": 0}


def run(main, scenario, seed, faults):
    """Runs `main` to the end through crashes; returns the world, the reports and how it ended."""
    world = World(scenario)
    dice = Dice(seed, faults)
    ctx = Ctx(world, dice, budget=20_000)
    crashes = 0
    while True:
        try:
            main(ctx)
            return world, ctx.reports, "returned", crashes
        except Crash:
            crashes += 1
            if dice.roll("outage"):
                world.now += 2 * DAY
                world.outages += 1
            if crashes > 60:
                return world, ctx.reports, "stuck: too many crashes", crashes
        except Stuck:
            return world, ctx.reports, "stuck: too many steps", crashes
        except Unknown:
            # Not handled: the process dies of it, and its supervisor starts it again.
            crashes += 1
            if crashes > 60:
                return world, ctx.reports, "stuck: too many crashes", crashes
        except Exception as e:  # the program's own bug
            return world, ctx.reports, f"failed: {type(e).__name__}: {e}", crashes
