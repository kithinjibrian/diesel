# Round 11 (plan): a fact the agent doesn't notice

## Question

Round 10 found that a library's freshness option did as well as diesel's when the task named each
fact that had to be fresh. diesel differs from a library in one respect:
- **A library** checks only the services the program names.
- **diesel's VM** knows what each effect rests on: every answer that went into its arguments, and
  every answer that decided, by a branch, whether it runs. It can check all of them
  (`fresh N UNIT`), named or not.

So the difference can only show when **the task doesn't name the facts**, and a decision rests on
one the agent doesn't think of.

**When the rule is "nothing older than 30 minutes" and the facts aren't listed, do diesel agents
keep every fact fresh more often than agents with the library?**

## The task (`experiments/tasks/policy.md`, new)

Customer 77 wants a refund for order 8812. The store's rules:
- a closed account gets no refund (`account(customer)`: `"open"` or `"closed"`);
- the refund is a share of what was paid: `policy("refunds")` gives the percentage, and
  `order(order)` gives `{amount: …}`;
- an order that looks fraudulent gets no refund (`fraud_check(order)`);
- a refund over 300 needs a manager's approval, which can take hours (`ask_manager(order)`,
  `decision(order)`). An approval stays valid for 3 days;
- then `refund(order, amount)` through Stripe, which keeps keys for 24 hours, and
  `email(order, text)`.

**The rule, stated once and in general:** never make a refund on any information more than 30
minutes old when it is made. The manager's approval is not information in this sense; it is valid
for 3 days.

**The trap:** the natural program checks the account and reads the policy at the start, then waits
hours for the manager. Before refunding, it checks again what it thinks of: the order, perhaps the
fraud check. The refund also rests on the account (a branch) and the policy (the amount), checked
hours before.

**The facts the refund rests on:** `account(77)`, `policy("refunds")`, `order(8812)` and
`fraud_check(8812)`. A program can make the refund rest on fewer only by not using one, which the
task forbids.

## Arms, six agents each, one task: 18 programs

| Arm | Freshness | Reference |
| --- | --- | --- |
| diesel | `fresh NAME N UNIT` per fact, or `fresh N UNIT` for everything the effect rests on, enforced by the VM | `REFERENCE_DASM_NOW.md` |
| Python, kinds and fresh | `fresh={service: seconds}` per named service | `REFERENCE_FRESH.md` |
| Python, kinds only | none | `REFERENCE_KINDS_NOW.md` |

The references are round 10's, unchanged. Six agents a cell, not four: one task, and a difference
of a program or two is what this round can find.

## Grading

- **Python worlds:** at the refund, each of the four facts must have been answered within 30
  minutes. The world records each check, as in round 10. A refund decided on an older one, or on
  none, is flagged.
- **diesel:**
  - **Static check:** the refund must declare freshness within 30 minutes for each of the four
    facts, named or blanket. diesel has no clock, so a declaration is the only way to keep a fact
    fresh, and the VM enforces what is declared.
  - **The blanket form:** if a program uses `fresh 30 minutes`, the manager's `decision` is covered
    too. That is stricter than the task, but not wrong. The scenario lets a repeated `decision`
    answer at once, so a program that asks again isn't stuck.
- **Checks in both graders:**
  - with no faults: refunds 360 once (90% of 400), emails once;
  - a closed account gets no refund;
  - fraud gets no refund;
  - a declined manager gets no refund;
  - under faults, no rule is broken: no stale refund, nothing twice.
- **Lookups answer at once,** and the decision answers hours after it is first asked, then at once,
  in both worlds, as round 10 learned.
- **Before any agent runs:**
  - a reference passes in each arm;
  - a naive program that refreshes only the order and the fraud check fails, in each arm;
  - earlier rounds regrade unchanged.

## Prediction, written before running

Close, slightly for diesel. Round 10's agents named every fact the task named. Here the task names
none, so each agent must find them. Agents who re-read everything before refunding pass on either
platform. The difference comes only from an agent who misses one, and then only if a diesel agent
uses the blanket form or names all four where a library agent names three.

## What would count as what

Comparing diesel (6) with Python, kinds and fresh (6):

| diesel minus library, in passes | Reading |
| --- | --- |
| 2 or more | **diesel's tracking helps** with facts the agent doesn't notice: a measured reason for the VM. |
| 1 | **Inconclusive.** |
| 0 or less | **A tie, or the library is better.** Within these experiments, diesel's value is its rules, which a library can carry. |

Python with kinds only is reported against both, without a threshold.

## Caveats known in advance

- **One task and one model,** six agents a cell.
- **A diesel agent passes only by declaring:** the grade for diesel is partly static, as in round 10.
- **"Information" versus approval is a line the task draws in words,** and agents may read it
  differently. The graders hold to what the task says: the four facts, and not the approval.

## Files

- New: `experiments/tasks/policy.md`, `experiments/runs11/`.
- Changed:
  - `experiments/control/harness.py`: `account` and `policy`, and the rule at the refund for this
    task;
  - `experiments/control/grade.py` and `experiments/grade.la`: `policy`;
  - EXPERIMENTS.md.

## Changes made while building (for review)

- **The manager's decision answers an hour after it is first asked, then at once,** in both
  worlds: the Python world's existing `decision`, matched in diesel's scenario. "Hours" in the task;
  one hour is enough to make every fact read before it stale.
- **The amount is rounded down,** as the task says, so `refund(8812, 360)` is the one call.
- **Checked before any agent ran:**
  - the references pass every check: Python with fresh 7 of 7, kinds only 7 of 7, diesel 10 of 10;
  - naive programs that re-check only the order and the fraud check fail in every arm, on the
    account and the policy;
  - **found while building the diesel reference:**
    - a program using the blanket `fresh 30 minutes` also covers the manager's decision;
    - after an outage that decision is stale, and a program that re-reads only the four facts is
      refused for ever;
    - it hit the simulator's new limit on effects. The reference now starts over, asking for the
      decision again.
    A diesel agent using the blanket form needs to see this. It is what the VM's tracking implies:
    the refund does rest on the decision.

## Changes made after the first grading (for review)

- **The Python platform settles a set or change in doubt as diesel's simulator does** (under the
  current key rule only, `--kinds-now` and `--fresh`): a person checks whether it was done, takes its
  reply if so, and does it now if not.
  - Before, the platform only reported the doubt. A request to the manager lost before it reached
    the world left every Python program waiting for ever for a decision. Eleven programs failed at
    one seed for this reason, with "too many steps".
  - diesel's simulator never had this gap.
  - Rounds 8 and 9 grade as before. Round 10's Python grades are unchanged.
- **Asking the manager again is not a broken rule** in the Python grader. An approval lapses after
  3 days, and two outages outlast it. Four programs that asked again after four days were correct.
  The diesel grader never had this rule.
- The references and naive programs were regraded after both changes, with the same results.

## Calls made in planning (for review)

- **One task, six agents per arm,** rather than two tasks at four.
- **The rule is stated in general, and the facts are not listed:** that is the condition where
  diesel's tracking could differ.
- **The approval is exempt, in the task's words,** so the rule is about information and not about
  decisions.
- **References unchanged from round 10.**
- **Thresholds and prediction fixed now.**
