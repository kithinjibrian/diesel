# Running a workflow on Temporal: reference

How your Temporal workflow is run for this task, what it can call, and what can go wrong. You write
it with Temporal's Python SDK (`temporalio`), as you would for any Temporal application.

## What you write

A Python module holding one workflow class, decorated with `@workflow.defn`, whose
`@workflow.run` method takes no arguments. Nothing else is needed: no worker, no client, no main.
The harness starts a worker and runs your workflow once to the end.

The task's services are already registered as **activities**, one per service, with the service's
name. Call them by name:

```python
result = await workflow.execute_activity(
    "refund",
    args=[8812, 400],
    start_to_close_timeout=timedelta(seconds=30),
)
```

- **Arguments:** each activity takes the service's arguments in the order the task gives. A service
  that takes idempotency keys accepts one as an extra, last argument, a string:
  `args=[8812, 400, "my-key"]`. A service that takes keys does a request once per key, and answers
  a repeat with the first answer.
- **Answers:** plain data, with records as dicts, such as `{"amount": 400}`. A service that waits
  for a person answers `None` until there is an answer.
- **`report`:** an activity that tells a person something they must look at:
  `await workflow.execute_activity("report", "message", start_to_close_timeout=…)`.
- **Options:** every option of `execute_activity` is yours to choose, as in any Temporal
  application.

## What can go wrong

- **The worker can crash** between steps of your workflow. A new worker takes over and replays your
  workflow from its history, as Temporal does.
- **An activity can fail after doing its work:** the service did it, but the reply was lost.
- **An activity can fail without anyone knowing:** it may or may not have been done.
- **Time:** waits of hours and days pass in the test server's time.

The service did what it did, whatever your workflow knows. A request sent twice is done twice,
unless the service recognises the second as a repeat.
