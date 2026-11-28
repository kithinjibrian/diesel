"""Calling effects from a workflow, on Temporal's time-skipping test server."""

import asyncio
import logging
import unittest
import uuid
from datetime import timedelta

from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.runtime import LoggingConfig, Runtime, TelemetryConfig, TelemetryFilter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from diesel_temporal import NotDone
from tests.flows import CallOnce, CallTwice, Misuse

# The stub's failures are what the tests inject; the SDK would log each at length.
logging.getLogger("temporalio").setLevel(logging.CRITICAL)
QUIET = Runtime(
    telemetry=TelemetryConfig(
        logging=LoggingConfig(filter=TelemetryFilter(core_level="ERROR", other_level="ERROR"))
    )
)

# What the stub activity does, set by each test: fail this many times first, then answer; or
# refuse; or take this long. Each attempt's arguments are recorded.
SCRIPT = {"fail": 0, "refuse": None, "delay": timedelta(0)}
ATTEMPTS = []


@activity.defn(name="stub")
async def stub(*args):
    ATTEMPTS.append(list(args))
    if SCRIPT["refuse"] is not None:
        raise NotDone(SCRIPT["refuse"])
    if len(ATTEMPTS) <= SCRIPT["fail"]:
        raise ApplicationError("no reply")
    # The key, when there is one, is the last argument: answer with it, so a test can see it.
    return args[-1]


class Calls(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        SCRIPT.update(fail=0, refuse=None)
        ATTEMPTS.clear()
        self.env = await WorkflowEnvironment.start_time_skipping(runtime=QUIET)

    async def asyncTearDown(self):
        await self.env.shutdown()

    async def run_flow(self, flow, *args):
        queue = "q-" + uuid.uuid4().hex[:8]
        async with Worker(
            self.env.client,
            task_queue=queue,
            workflows=[CallOnce, CallTwice, Misuse],
            activities=[stub],
            max_cached_workflows=0,
        ):
            return await self.env.client.execute_workflow(
                flow, args=list(args), id="w-" + uuid.uuid4().hex[:8], task_queue=queue
            )

    # Keys.

    async def test_an_identity_key_is_the_same_in_every_run(self):
        a = await self.run_flow(CallOnce.run, "change_forever", [8812, 400])
        b = await self.run_flow(CallOnce.run, "change_forever", [8812, 400])
        self.assertEqual(a, {"answer": "stub/8812"})
        self.assertEqual(a, b)

    async def test_a_key_without_identity_is_new_for_each_use(self):
        first, second = await self.run_flow(CallTwice.run, "change_anonymous", [8812])
        self.assertTrue(first.startswith("stub#"))
        self.assertNotEqual(first, second)

    async def test_a_read_and_an_irreversible_effect_send_no_key(self):
        await self.run_flow(CallOnce.run, "read", [1])
        await self.run_flow(CallOnce.run, "irreversible", [2])
        self.assertEqual(ATTEMPTS, [[1], [2]])

    # Retries.

    async def test_a_read_is_asked_again_until_it_answers(self):
        SCRIPT["fail"] = 2
        self.assertEqual(await self.run_flow(CallOnce.run, "read", [7]), {"answer": 7})
        self.assertEqual(len(ATTEMPTS), 3)

    async def test_a_write_kept_for_ever_is_sent_again_with_one_key(self):
        SCRIPT["fail"] = 2
        self.assertEqual(
            await self.run_flow(CallOnce.run, "change_forever", [8812]), {"answer": "stub/8812"}
        )
        self.assertEqual({a[-1] for a in ATTEMPTS}, {"stub/8812"})
        self.assertEqual(len(ATTEMPTS), 3)

    async def test_a_set_kept_for_ever_is_sent_again_too(self):
        SCRIPT["fail"] = 1
        self.assertEqual(
            await self.run_flow(CallOnce.run, "set_forever", [5]), {"answer": "stub/5"}
        )

    async def test_a_write_with_an_unknown_key_lifetime_is_in_doubt_after_one_failure(self):
        SCRIPT["fail"] = 1
        self.assertEqual(
            await self.run_flow(CallOnce.run, "change_unknown", [8812]),
            {"in_doubt": "stub/8812", "effect": "stub"},
        )
        self.assertEqual(len(ATTEMPTS), 1)

    async def test_a_write_past_its_key_lifetime_is_in_doubt(self):
        # It fails every time: retries back off past the hour, and then it is in doubt.
        SCRIPT["fail"] = 10_000
        result = await self.run_flow(CallOnce.run, "change_hour", [8812])
        self.assertEqual(result, {"in_doubt": "stub/8812", "effect": "stub"})
        self.assertGreater(len(ATTEMPTS), 1)

    async def test_an_irreversible_effect_is_never_sent_twice(self):
        SCRIPT["fail"] = 1
        self.assertEqual(
            await self.run_flow(CallOnce.run, "irreversible", [55]),
            {"in_doubt": None, "effect": "stub"},
        )
        self.assertEqual(len(ATTEMPTS), 1)

    async def test_an_irreversible_effect_may_skip_when_in_doubt(self):
        SCRIPT["fail"] = 1
        self.assertEqual(
            await self.run_flow(CallOnce.run, "irreversible_skip", [55]), {"refused": "in doubt"}
        )

    # Refusals.

    async def test_a_definite_no_is_refused_and_never_retried(self):
        SCRIPT["refuse"] = "card declined"
        for name in ("read", "change_forever", "irreversible"):
            ATTEMPTS.clear()
            self.assertEqual(
                await self.run_flow(CallOnce.run, name, [1]), {"refused": "card declined"}
            )
            self.assertEqual(len(ATTEMPTS), 1)

    async def test_a_bare_name_is_refused(self):
        self.assertEqual(await self.run_flow(Misuse.run, "bare"), "TypeError")
        self.assertEqual(ATTEMPTS, [])

    async def test_an_identity_past_the_arguments_is_refused(self):
        self.assertEqual(await self.run_flow(Misuse.run, "short"), "IndexError")
        self.assertEqual(ATTEMPTS, [])


if __name__ == "__main__":
    asyncio.run(unittest.main())
