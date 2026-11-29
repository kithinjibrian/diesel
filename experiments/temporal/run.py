"""Runs an agent's Temporal workflow under faults, against the same world as the Python harness.

    run(path, scenario, seed, faults) -> (world, reports, ending, crashes)

as `harness.run` returns, so `grade.py`'s checks work unchanged (`grade.py --temporal`).

The workflow runs on Temporal's time-skipping test server, with its own worker. Each service is an
activity of the same name over `harness.World`. Faults come from the seed, at round 8's rates:
- an activity's reply is lost: it does the work, then fails;
- an unknown reply: it fails, having done the work half the time;
- a worker crash: after an activity completes, the worker is shut down and a new one started, so
  the workflow replays from its history;
No outages: the test server won't skip time while a workflow waits for a worker, and moving only
the world's clock would leave the workflow's own clock behind. Runs compared with this one are
graded without outages too (`grade.py --no-outage`).
Temporal decides, from the workflow's options, whether a failed activity is tried again.
"""

import asyncio
import importlib
import logging
import os
import shutil
import sys
import tempfile
import uuid
from datetime import timedelta

from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.runtime import LoggingConfig, Runtime, TelemetryConfig, TelemetryFilter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

# Failed activities are the faults we inject, logged by the SDK at length; only worse is shown.
logging.getLogger("temporalio").setLevel(logging.CRITICAL)
QUIET = Runtime(telemetry=TelemetryConfig(
    logging=LoggingConfig(filter=TelemetryFilter(core_level="ERROR", other_level="ERROR"))))

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "control"))
import harness  # noqa: E402

# Each service a task may call, and how many arguments it takes before the optional key.
SERVICES = {
    "returns": 1, "fraud_check": 1, "ask_manager": 1, "decision": 1, "refund": 2, "email": 2,
    "inbox": 1, "classify": 1, "review": 1, "order": 1, "reply": 2,
    "crm_status": 2, "ticket_note": 2, "slack_post": 2,
    "set_tier": 2, "award": 2, "open_case": 2, "book_call": 1,
}
# Wall-clock limit on one run, so a program that never ends is stopped. Generous: a correct program
# may poll a person every few minutes for days of test-server time, hundreds of activity calls.
RUN_SECONDS = int(os.environ.get("GRADE_RUN_SECONDS", "900"))  # wall-clock limit per run
ATTEMPTS = 3  # a run that hangs is tried this many times, the same seed each time
LONGEST = timedelta(days=30)  # workflow time: a run still going after this is stuck


class Faults:
    """The seed's faults, and what a crash asks of the worker loop."""

    def __init__(self, seed, faults):
        self.dice = harness.Dice(seed, faults)
        self.crash = asyncio.Event()

    def roll(self, what):
        return self.dice.roll(what)


def services(world, faults, reports):
    """The activities: each service, plus `report`, over `world`, failing as `faults` says."""

    def make(name, n):
        async def call(*args):
            params, key = list(args[:n]), (args[n] if len(args) > n else None)
            world.now = max(world.now, int(activity.info().started_time.timestamp()))
            if faults.roll("unknown"):
                # Sent, but no one knows whether it was done.
                if faults.dice.rng.random() < 0.5:
                    world.serve(name, params, key)
                raise ApplicationError(f"{name}: no reply")
            reply = world.serve(name, params, key)
            if faults.roll("lost_reply"):
                raise ApplicationError(f"{name}: the reply was lost")
            if faults.roll("crash"):
                faults.crash.set()
            return reply

        call.__name__ = name
        return activity.defn(name=name, dynamic=False)(call)

    async def report(message):
        reports.append(str(message))

    acts = [make(name, n) for name, n in SERVICES.items()]
    acts.append(activity.defn(name="report")(report))
    return acts


def workflow_class(path):
    """The module at `path`, imported under a name the sandbox can import again, and its workflow."""
    folder = tempfile.mkdtemp()
    name = "agent_" + uuid.uuid4().hex[:12]
    shutil.copy(path, os.path.join(folder, name + ".py"))
    sys.path.insert(0, folder)
    module = importlib.import_module(name)
    found = [v for v in vars(module).values()
             if isinstance(v, type) and hasattr(v, "__temporal_workflow_definition")]
    if len(found) != 1:
        raise ValueError(f"expected one @workflow.defn class, found {len(found)}")
    return found[0]


async def one(cls, world, seed, faults):
    f = Faults(seed, faults)
    reports = []
    crashes = 0
    acts = services(world, f, reports)
    async with await WorkflowEnvironment.start_time_skipping(runtime=QUIET) as env:
        # The world's clock starts at the server's.
        world.now = world.start = int((await env.get_current_time()).timestamp())
        queue = "q-" + uuid.uuid4().hex[:8]
        handle = None
        while True:
            # No workflow cache: with one, runs hang after a simulated crash on the test server,
            # even with a short sticky wait. So every step replays the whole history, and a run
            # that polls for days is slow.
            worker = Worker(env.client, task_queue=queue, workflows=[cls], activities=acts,
                            max_cached_workflows=0)
            async with worker:
                if handle is None:
                    handle = await env.client.start_workflow(
                        cls.run, id="run-" + uuid.uuid4().hex[:8], task_queue=queue,
                        execution_timeout=LONGEST)
                result = asyncio.ensure_future(handle.result())
                crash = asyncio.ensure_future(f.crash.wait())
                done, _ = await asyncio.wait({result, crash}, return_when=asyncio.FIRST_COMPLETED)
                if result in done:
                    crash.cancel()
                    try:
                        result.result()
                        return world, reports, "returned", crashes
                    except Exception as e:
                        cause = e.__cause__ or e
                        return world, reports, f"failed: {type(cause).__name__}: {cause}", crashes
                result.cancel()
            # The worker is gone; a new one replays the workflow from its history.
            f.crash.clear()
            crashes += 1


def run(path, scenario, seed, faults):
    """Runs the workflow at `path` once; returns as `harness.run` does."""
    cls = workflow_class(path)
    # The harness itself now and then hangs at a simulated crash, a race in stopping a worker on
    # the test server. A program's run under a seed is fixed, so a run that hangs is tried again
    # with the same seed: a program that never ends hangs every time, a harness hang doesn't.
    for _ in range(ATTEMPTS):
        world = harness.World(scenario)
        try:
            return asyncio.run(asyncio.wait_for(one(cls, world, seed, faults), RUN_SECONDS))
        except asyncio.TimeoutError:
            pass
    return world, [], "stuck: ran too long", 0
