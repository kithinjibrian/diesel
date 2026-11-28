"""A simulated durable-execution platform, in the style of Temporal, DBOS or Restate.

A program is a module with `workflow(ctx)`. The platform journals the result of every call, sleep,
clock reading and report. After a crash, the workflow runs again from the top; whatever the journal
already holds comes back from it without reaching the world, so a replayed workflow takes the same
path. Calls run at least once: a call whose reply is lost or unknown is retried by the platform,
with the same key, unless the program limits its attempts.

It uses the plain harness's `World`, `Dice` and faults, so the services, their keys and the count
of what was really done are identical between the platforms.
"""

import copy

import harness
from harness import DAY, Crash, Stuck


class ActivityFailed(Exception):
    """A call gave up after its attempts: it may or may not have been done."""


class BadKind(Exception):
    """A call declared no kind, or one that isn't a kind."""


class Nondeterminism(Exception):
    """A replayed workflow asked for something other than what the journal holds."""


class InDoubt:
    """What a call in doubt answers: it may or may not have been done, and a person was told."""

    def __repr__(self):
        return "IN_DOUBT"


IN_DOUBT = InDoubt()

KINDS = ("read", "set", "change", "irreversible")


class Platform:
    """What survives a crash: the journal, and how many times each call in flight was tried."""

    def __init__(self):
        self.journal = []  # (kind, what, outcome); outcome ("ok", value) or ("failed", why)
        # How much of the journal is saved. Clock readings past it are lost in a crash: as on
        # these platforms, they are saved with the next step, not on their own.
        self.saved = 0
        # journal position -> (attempts so far, what), for a call in flight
        self.tries = {}
        # journal position -> when a call was first sent, for keys the service may forget
        self.first = {}


class Ctx:
    """What a workflow is given: calls, durable time, and a person to tell."""

    ActivityFailed = ActivityFailed

    def __init__(self, world, dice, platform, budget):
        self._world = world
        self._dice = dice
        self._platform = platform
        self._budget = budget
        self._at = 0  # the next journal position this run of the workflow reaches
        self.reports = []

    def _step(self):
        self._budget[0] -= 1
        if self._budget[0] < 0:
            raise Stuck("too many steps")

    def _replayed(self, kind, what):
        """The journal's outcome at this position if it is already there; checks it matches."""
        journal = self._platform.journal
        if self._at >= len(journal):
            return None
        got_kind, got_what, outcome = journal[self._at]
        if (got_kind, got_what) != (kind, what):
            raise Nondeterminism(f"replay asked for {kind} {what}, the journal holds {got_kind} {got_what}")
        self._at += 1
        return outcome

    def _record(self, kind, what, outcome):
        self._platform.journal.append((kind, what, copy.deepcopy(outcome)))
        self._at += 1
        self._platform.saved = len(self._platform.journal)
        if self._dice.roll("crash"):
            raise Crash("after recording")

    @staticmethod
    def _give(outcome):
        if outcome[0] == "failed":
            raise ActivityFailed(outcome[1])
        if outcome[0] == "doubt":
            return IN_DOUBT
        return copy.deepcopy(outcome[1])

    def call(self, name, *args, key=None, attempts=None):
        """Calls service `name`, at least once until it answers, or at most `attempts` times."""
        self._step()
        what = (name, copy.deepcopy(list(args)), key)
        outcome = self._replayed("call", what)
        if outcome is not None:
            return self._give(outcome)
        if self._dice.roll("crash"):
            raise Crash("before sending")
        # Scheduling the call saves the clock readings before it.
        self._platform.saved = len(self._platform.journal)
        at = len(self._platform.journal)
        tried, was = self._platform.tries.get(at, (0, what))
        if was != what:
            # The call in flight here was scheduled by an earlier run that took another path.
            raise Nondeterminism(f"replay asked for call {what}, call {was} is in flight")
        while True:
            if attempts is not None and tried >= attempts:
                self._platform.tries.pop(at, None)
                self._record("call", what, ("failed", f"{name}: gave up after {tried} attempts"))
                raise ActivityFailed(f"{name}: gave up after {tried} attempts")
            tried += 1
            self._platform.tries[at] = (tried, what)
            self._world.now += 1
            if self._dice.roll("unknown"):
                # The reply never came: maybe done, maybe not. The platform tries again.
                if self._dice.rng.random() < 0.5:
                    self._world.serve(name, list(args), key)
                continue
            reply = self._world.serve(name, list(args), key)
            if self._dice.roll("lost_reply"):
                # Done, but the worker died before the result was recorded.
                raise Crash("its reply was lost")
            self._platform.tries.pop(at, None)
            self._record("call", what, ("ok", reply))
            return copy.deepcopy(reply)

    def now(self):
        """The time, in whole seconds; a replay sees the time the first run saw.

        As on these platforms, the reading is kept in the journal so a replay takes the same path,
        but it is saved only with the next step: a crash before then loses it, and the replay reads
        the clock again.
        """
        outcome = self._replayed("now", None)
        if outcome is not None:
            return outcome[1]
        t = self._world.now
        self._platform.journal.append(("now", None, ("ok", t)))
        self._at += 1
        return t

    def sleep(self, seconds):
        """Waits; a sleep already over when replayed doesn't wait again."""
        self._step()
        seconds = max(0, int(seconds))
        outcome = self._replayed("sleep", seconds)
        if outcome is not None:
            return
        self._world.now += seconds
        self._record("sleep", seconds, ("ok", None))

    def report(self, message):
        """Tells a person something they must look at, once; the workflow goes on."""
        self._step()
        message = str(message)
        if self._replayed("report", message) is not None:
            return
        self.reports.append(message)
        self._record("report", message, ("ok", None))


class KindsCtx(Ctx):
    """A workflow's calls on the platform with kinds: each declares what it does to the world, and
    the platform retries it by diesel's rule for that kind."""

    IN_DOUBT = IN_DOUBT

    def call(self, name, *args, kind=None, key=None, remembers=None):
        """Calls service `name`; `kind` decides what happens after a lost or unknown reply."""
        if kind not in KINDS:
            raise BadKind(f"{name}: kind must be one of {', '.join(KINDS)}, not {kind!r}")
        self._step()
        what = (name, copy.deepcopy(list(args)), kind, key, remembers)
        outcome = self._replayed("call", what)
        if outcome is not None:
            return self._give(outcome)
        if self._dice.roll("crash"):
            raise Crash("before sending")
        self._platform.saved = len(self._platform.journal)
        at = len(self._platform.journal)
        tried, was = self._platform.tries.get(at, (0, what))
        if was != what:
            raise Nondeterminism(f"replay asked for call {what}, call {was} is in flight")
        first = self._platform.first.setdefault(at, self._world.now)
        if kind in ("set", "change") and key is None:
            # As diesel keys an effect without an identity: by its place in this run.
            key = f"place-{at}"
        sent_key = key if kind != "read" else None
        while True:
            if tried > 0:
                doubt = (
                    kind == "irreversible"
                    or (kind in ("set", "change") and remembers is not None
                        and self._world.now - first > remembers)
                )
                if doubt:
                    self._platform.tries.pop(at, None)
                    why = f"{name}{tuple(args)}: in doubt, may or may not have been done"
                    self.reports.append(why)
                    self._record("call", what, ("doubt", why))
                    return IN_DOUBT
            tried += 1
            self._platform.tries[at] = (tried, what)
            self._world.now += 1
            if self._dice.roll("unknown"):
                if self._dice.rng.random() < 0.5:
                    self._world.serve(name, list(args), sent_key)
                continue
            reply = self._world.serve(name, list(args), sent_key)
            if self._dice.roll("lost_reply"):
                raise Crash("its reply was lost")
            self._platform.tries.pop(at, None)
            self._record("call", what, ("ok", reply))
            return copy.deepcopy(reply)


def run(workflow, scenario, seed, faults, kinds=False):
    """Runs `workflow` to the end through crashes; returns as `harness.run` does.

    With `kinds`, every call declares its kind, and the platform retries it by diesel's rules.
    """
    world = harness.World(scenario)
    dice = harness.Dice(seed, faults)
    platform = Platform()
    budget = [20_000]
    reports = []
    crashes = 0
    while True:
        ctx = (KindsCtx if kinds else Ctx)(world, dice, platform, budget)
        try:
            workflow(ctx)
            return world, reports + ctx.reports, "returned", crashes
        except Crash:
            del platform.journal[platform.saved :]
            reports += ctx.reports
            crashes += 1
            if dice.roll("outage"):
                world.now += 2 * DAY
                world.outages += 1
            if crashes > 60:
                return world, reports, "stuck: too many crashes", crashes
        except Stuck:
            return world, reports + ctx.reports, "stuck: too many steps", crashes
        except BadKind as e:
            return world, reports + ctx.reports, f"failed: {e}", crashes
        except Nondeterminism as e:
            return world, reports + ctx.reports, f"failed: nondeterminism: {e}", crashes
        except ActivityFailed as e:
            # Not handled: the workflow fails, as on these platforms, and no one is told.
            return world, reports + ctx.reports, f"failed: ActivityFailed: {e}", crashes
        except Exception as e:  # the program's own bug
            return world, reports + ctx.reports, f"failed: {type(e).__name__}: {e}", crashes
