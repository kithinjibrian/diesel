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


class Nondeterminism(Exception):
    """A replayed workflow asked for something other than what the journal holds."""


class Platform:
    """What survives a crash: the journal, and how many times each call in flight was tried."""

    def __init__(self):
        self.journal = []  # (kind, what, outcome); outcome ("ok", value) or ("failed", why)
        # How much of the journal is saved. Clock readings past it are lost in a crash: as on
        # these platforms, they are saved with the next step, not on their own.
        self.saved = 0
        # journal position -> (attempts so far, what), for a call in flight
        self.tries = {}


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


def run(workflow, scenario, seed, faults):
    """Runs `workflow` to the end through crashes; returns as `harness.run` does."""
    world = harness.World(scenario)
    dice = harness.Dice(seed, faults)
    platform = Platform()
    budget = [20_000]
    reports = []
    crashes = 0
    while True:
        ctx = Ctx(world, dice, platform, budget)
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
        except Nondeterminism as e:
            return world, reports + ctx.reports, f"failed: nondeterminism: {e}", crashes
        except ActivityFailed as e:
            # Not handled: the workflow fails, as on these platforms, and no one is told.
            return world, reports + ctx.reports, f"failed: ActivityFailed: {e}", crashes
        except Exception as e:  # the program's own bug
            return world, reports + ctx.reports, f"failed: {type(e).__name__}: {e}", crashes
