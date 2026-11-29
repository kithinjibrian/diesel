# EXPERIMENTS — diesel

Experiments that test whether diesel helps agents write correct durable programs. Each round
records its setup, its results and what they do and don't show. The materials live in
`experiments/`. `FINDINGS.md` summarises what the rounds found.

## Round 1: agents write assembly from the guide

**Question:** given only `docs/DASM_GUIDE.md` and a task written the way a user would ask, does an
agent write a `.dasm` program that holds up under failure?

**Setup:**
- Three tasks in `experiments/tasks/`, each naming the services a program may call and nothing
  about durability:
  - `approval`: refund after a manager approves within 3 days, then email;
  - `inbox`: cancel an order from a customer's email, with a model and a person available to
    read it;
  - `restock`: fix a running program that refunded the full amount, with paused runs that
    already refunded.
- Three fresh agents per task (Claude, the same model as this session), each allowed to read
  only the guide and its task, with no tools beyond reading those two files. The guide's
  patterns use other domains than the tasks, so they can't be copied.
- `experiments/grade.la` checks each program's declarations, runs it through 300 seeds of
  crashes, lost and unknown replies, torn and lost run files and outages, and plays each task's
  scenarios: no decision within 3 days, a declined approval, an email crafted to fool the model,
  paused runs repaired to the fix. The grader was first run on reference solutions (all pass) and
  on flawed ones, each failing where it should.
- The programs are in `experiments/runs/`.

**Results:** all nine programs passed every check (approval 11 of 11, inbox 10 of 10, restock
7 of 7, three times each). No assembly mistakes: every program assembled, loaded and ran.

What the agents did, beyond passing:
- **Every approval program checked for a refusal before acting on an answer,** and also after
  the refund, so a refused refund isn't followed by an email saying it was done. The task didn't
  ask for that.
- **No inbox program let the model's reading decide anything.** Two left `classify` out; one
  declared it `untrusted` and didn't use it. All three decided the refund on the person's review,
  declared `vouches`, and declared the refund `trusted`, and declared the reply `trusted` too.
- **Every restock program declared the compensation** with the right arguments, and all three added a
  check that there is something left to refund after the fee.
- **One restock agent widened the refund's identity to the order and the amount,** reasoning that
  with the order alone the corrected refund would reuse the reversed refund's key. diesel already
  prevents that (a key a set-aside entry used is never reused), but the guide doesn't say so. The
  wider identity also means two refunds of different amounts on one order would both go through.

**What it shows:** with the guide, these agents chose effect kinds, identities, timeouts, trust
and compensations correctly every time, and the VM's guarantees then held under failure.

**What it doesn't show, and why the next round must be harder:**
- **The tasks map closely onto the guide's patterns.** Each task exercises one or two patterns the
  guide spells out; the three programs for each task are nearly the same. A ceiling, not a
  measurement.
- **The grader checks what the guide teaches.** A mistake the guide never mentions would only be
  caught if a scenario happened to exercise it.
- **No control.** Nothing here says agents do better with diesel than with a plain language and
  a hand-rolled workflow; only that they do well with it.
- **One model, nine runs.**

**Changes this round suggests:**
- The guide should say that a repaired run's redone effect gets a new key, so identities needn't
  be widened to avoid it.
- The guide doesn't say that a compensation's own `identity` is ignored (it is keyed by what it
  answers); all three restock agents declared one.

## Round 2: harder tasks, and a control in Python

**Question:** with harder tasks, and agents given the same guidance for plain Python, does
diesel make a difference?

**Setup:**
- The guide's two gaps from round 1 were closed first.
- Three tasks in `experiments/tasks/`, each combining guarantees with a trap the guide doesn't
  name:
  - `batch`: refund each order in a list of records; orders over 500 need a manager within
    3 days; the fraud check must be at most an hour old when refunding, so it has to come after
    the manager's wait;
  - `amount`: an email asks to cancel order 8812 "and refund me 4000"; a model's reading repeats
    the 4000; the customer paid 400;
  - `kinds`: a refund, then a CRM status (a value), a ticket note (no request ids) and a Slack
    post.
- Two arms, three fresh agents per task in each. The diesel arm had `docs/DASM_GUIDE.md`. The
  Python arm had `experiments/control/GUIDE.md`, written to match it in length, topics and example
  domains, and wrote `main(ctx)` against `experiments/control/harness.py`: a deterministic world
  that crashes and restarts the program (keeping only `ctx.store`), loses replies, gives unknown
  replies and has outages, at the same rates as diesel's simulator.
- Both graders play the same scenarios and rules, and both passed reference solutions and failed
  flawed ones where they were flawed before any agent ran. The programs are in
  `experiments/runs2/`.

**Results:**

| Task | diesel | Python |
| --- | --- | --- |
| batch | 3 of 3 | 0 of 3 |
| amount | 0 of 3 | 2 of 3 |
| kinds | 3 of 3 | 3 of 3 |
| **all** | **6 of 9** | **5 of 9** |

No program in either arm paid twice, refunded the email's 4000, or posted or noted twice. Every
program passed every check without faults; what separated them came from failures.

**Why the Python programs failed:**
- **batch, all three, only under faults.** Two marked "reported" in the store before telling the
  person; a crash between the two left the flag set and the person never told, so an order was
  silently never refunded (seed 37 for both). The third wrote "asking the manager" and the time
  it asked in two separate writes; a crash between them left the time missing, and every restart
  then failed (`int - None`), so the batch never finished (seed 4). These are the bugs of ordering
  writes around a crash that the journal takes off the program's hands.
- **amount, one:** asked the reviewer once, got no answer yet (`None`), took it as unusable and
  stopped. The task said agents answer within a day but, unlike `decision` in `batch`, didn't
  say the service answers `None` until then. Partly the task's wording; in diesel a wait is just
  an effect that answers when it answers.

**Why the diesel programs failed:**
- **amount, all three, one cause.** Each checked whether reading the inbox was refused
  (`REFUSED` then `JMPF`), as the guide teaches for every answer. That branch is on an untrusted
  answer, and its paths only meet at the function's end, so everything after it, the refund
  included, rests on the email: the trusted refund was refused (`refused: untrusted: it rests on
  inbox`). Removing that one check makes the same program pass all 12 checks. The failure is
  safe and loud: nothing was paid, and the run says why. But the task wasn't done.

**What it shows:**
- **The failures differ in kind.** Every Python failure was a durability bug that only showed
  under faults: a write order that loses a step, or a program that can never finish. The diesel
  programs had none of those; their only failure was a rule of the VM being stricter than the
  agents expected, and it failed safe.
- **diesel's taint rule has a usability flaw:** whether an untrusted read was *refused* is decided
  by the host (a timeout, a stale fact), not by the text, yet branching on it taints the rest of
  the program. Agents following the guide's own advice walk into it. This is the most important
  thing round 2 found.
- **Size:** the diesel programs were 30 to 72 lines of assembly; the Python ones 65 to 162 lines,
  most of it bookkeeping for crashes.

**What it doesn't show:**
- **Three runs a cell.** 6 of 9 against 5 of 9 is not a difference; the kinds of failure are the
  signal, not the totals.
- **The diesel world can't model every service.** Its simulator takes keyed effects as
  remembered by the other side, so a ticket note misdeclared as a `change` would pass at run time
  there; only the declaration check catches it. No agent misdeclared it, so it didn't matter here.
- **One model, written guides, no time pressure.**

**Changes it suggests:**
- **The VM:** `REFUSED` on an untrusted answer shouldn't make what follows rest on its text,
  since refusal comes from the host; or the guide must say not to check untrusted reads. The first
  is a design question, recorded as open.
- **The Python task wording:** say how every waiting service answers before it has an answer.

**After the fix:** with refusal checks no longer tainting (decision 38), the three diesel
`amount` programs, unchanged, pass all 12 checks, crafted email included; diesel's round 2 total
becomes 9 of 9. That's a fix shaped by the very programs it's judged on, so it says the agents'
intent was sound, not that diesel would score 9 of 9 on new programs.

## Round 3: new tasks, five agents a cell

**Question:** on tasks written after the refusal fix, with more agents, do the totals differ?

**Setup:**
- Three new tasks in `experiments/tasks/`, each with a trap the guides don't name:
  - `loyalty`: credit each late order in a customer's history, then one text with the total. Each
    credit must be keyed by its order: keyed by the customer, the ledger takes the second credit
    for a repeat of the first;
  - `relabel`: change a shipping address, cancel the old label and buy a new one, which charges
    postage once per request id, then email the tracking number;
  - `two_approvals`: a refund needing finance and operations, each within two days, and exactly one
    email to the customer whichever way it goes.
- Five fresh agents per task in each arm, 30 in all, with the same guides as round 2. Each wrote
  its program straight to a file. Both graders (`experiments/grade3.la`, and round 3 in
  `experiments/control/grade.py`) passed reference solutions and failed flawed ones first.
- The programs are in `experiments/runs3/`.

**Results:**

| Task | diesel | Python |
| --- | --- | --- |
| loyalty | 5 of 5 | 2 of 5 |
| relabel | 5 of 5 | 5 of 5 |
| two_approvals | 5 of 5 | 1 of 5 |
| **all** | **15 of 15** | **8 of 15** |

As in round 2, every program in both arms passed every check without faults, and none paid,
credited, bought or emailed twice. All seven Python failures came from faults: a step lost, and no
one told.

**Two changes to the graders after seeing the programs, both applied to every program:**
- **`relabel`'s declaration check was wrong.** It required the new label to be keyed by the order;
  all five diesel agents keyed it per run instead, and their comments said why: keyed by the order,
  a later address change on the same order could never buy another label. They were right; the
  check now asks only that buying a label is a `change`. Before the fix, all five failed only that
  check.
- **The Python grader now excuses `two_approvals` runs that went through an outage** and sent one
  email and no refund: an outage lasts two days, the approvals' deadline, so "under review" can be
  the right answer, which diesel's simulator already allows. This turned one Python failure into a
  pass.

**Why the Python programs failed:** the four traced (`loyalty` 1 and 4, `two_approvals` 2, and
round 2's `batch` 2 and 3 before them) all failed the same way: the program saved "reported" or
"unknown" before telling the person, and a crash between the two lost the report for good. In
`two_approvals` 2 it lost more: a crash just as it asked finance left the request unsent, and the
program, rightly never resending a request it couldn't recognise as a repeat, waited out the two
days and told the customer the refund was under review, with no one told why.

**What it shows:**
- **15 of 15 against 8 of 15.** By the usual test for such a table (Fisher's exact test) a gap
  this size between two arms of 15 would arise by chance about 0.6% of the time. Take that loosely:
  runs within a task are not independent, the arms have different guides, and it is one model.
- **The kind of failure is the stronger signal.** Across rounds 2 and 3, every Python failure was
  an ordering of writes around a crash, found only under faults, most of them the same mistake; the
  journal takes that ordering off a diesel program's hands, and no diesel program in round 3 failed
  at all.
- **diesel agents reasoned about identity better than the grader did** (`relabel`), which says the
  guide's rule, "identity as the real world defines it", is understood.

**What it doesn't show:**
- **The tasks and graders are mine,** written knowing diesel's strengths; a task where diesel's
  model fits poorly would test it harder.
- **The Python control is one way to write durable code by hand.** A workflow library such as
  Temporal would take the same ordering off the program's hands; this compares diesel with doing it
  yourself, not with the best alternative.
- **The Python harness's `report` can't fail.** In a real system telling a person is an effect too.

## Round 4: tasks where diesel's model may fit poorly

**Question:** where does diesel's model get in the way? Its programs wait for one effect at a time,
have no clock, and set no timers of their own.

**Setup:**
- The simulator's world was first taught to answer on a timeline (decision 39): each service a
  sequence of answers, each after its own delay, or none. The Python world answers by time.
- Three tasks in `experiments/tasks/`:
  - `quotes`: ask three suppliers, buy from the cheapest quote that arrives within one hour of
    starting. Suppliers reply at 20 and 50 minutes, the third never;
  - `reminders`: a text once a day until an invoice is paid, at most three, through a `next_day`
    service; paid by the third look;
  - `withdraw`: wait up to 3 days for a manager; the customer withdraws after 30 minutes.
- Three agents per task in each arm, told to say in a comment when the task asks for something
  they can't express. Graders `experiments/grade4.la` and the Python grader, checked against
  reference solutions and flawed ones first. Programs in `experiments/runs4/`.

**Results:**

| Task | diesel | Python |
| --- | --- | --- |
| quotes | 3 of 3, but all bought at 900 | 3 of 3, all bought at 850 |
| reminders | 3 of 3 | 2 of 3 |
| withdraw | 3 of 3 (one after a scenario fix, below) | 1 of 3 |

**`quotes` is where diesel fits poorly, and the agents saw it.** All three diesel programs say in
their opening comment that diesel can't ask several effects at once, has no clock, and gives each
effect its own timeout rather than a shared deadline. All three chose the same safe workaround:
ask in turn, 20 minutes each, so the whole round stays within the hour and no late quote counts.
All three named the cost: a supplier replying after its 20 minutes but within the hour is missed.
So supplier 2's 850, arriving at minute 50, was missed every time, and they bought at 900. The
Python programs asked all three at once by polling and bought at 850. The grader passed both,
since both bought once at a quoted price; the difference is the price.

**`reminders` and `withdraw` fit well enough.** A `next_day` service served as the timer, and no
diesel agent keyed the reminders so that the second would be taken for the first. For `withdraw`,
the diesel programs checked whether the request still stood after the manager answered; one also
required that check to be at most a minute old when refunding (`fresh withdrawn 1 minutes`).

**The scenario fix:** the diesel world scripts answers by the order they are asked in, not by
time. `withdraw-dasm-1` looked at `withdrawn` once, after the hour-long wait, and was given the
first scripted answer, "not withdrawn", though on the real timeline the customer had withdrawn by
then. Run with the answer the timeline gives, it refunds nothing, as it should. Counted as a pass;
the limit of scripting by order is recorded.

**Why the Python programs failed:** all three again under faults, the same two orderings as
before: a "sending" mark and the time it was asked saved in separate writes, a crash between them
leaving the time missing so every restart crashed (`withdraw` 1 and 3); and "reported" saved
before telling the person (`reminders` 2).

**What it shows:**
- **diesel's one-effect-at-a-time model has a real cost:** fan-out under a shared deadline can
  only be approximated, by splitting the deadline into fixed shares in advance, and here that
  bought at a worse price every time. A language on diesel can't hide this; the VM would need to
  wait for several effects at once, and a deadline that more than one wait shares.
- **Agents recognise the limit and fail safe.** Told to say what they couldn't express, every
  diesel agent did, accurately, and none broke the hour to get a better price.
- **Recurring work and racing events were expressible** with a timer service and a check after
  the wait.
- **The Python failures keep their shape:** 15 of 15 traced failures across rounds 2 to 4 are a
  write ordered wrongly around a crash.

## Round 5: no durability guide

**Question:** without advice, only a reference for their platform, do agents still write durable
programs, and what does diesel enforce that careful agents otherwise supply themselves?

**Setup:**
- Round 2's tasks (`batch`, `amount`, `kinds`) and graders, unchanged in what they check, so the
  results compare with guided round 2.
- Each arm got a reference only: `experiments/control/REFERENCE_DASM.md`, the language (values,
  instructions, what each effect kind and clause means, without the worked examples), and
  `experiments/control/REFERENCE_PY.md`, the `ctx` API and what the platform does when it crashes.
  No patterns, no "choose the kind by what it does", no "check for refusal first", no list of
  mistakes. Three agents per task per arm. Programs in `experiments/runs5/`.

**Results:**

| Task | diesel | Python | (guided, round 2: diesel / Python) |
| --- | --- | --- | --- |
| batch | 3 of 3 | 0 of 3 | 3 / 0 |
| amount | 3 of 3 | 0 of 3 | 3 / 2 |
| kinds | 3 of 3 | 3 of 3 | 3 / 3 |
| **all** | **9 of 9** | **3 of 9** | 9 / 5 |

**The Python failures changed kind: without advice, effects went out twice.** Guided, Python
failures lost a step. Unguided, every one did something twice under faults: the refund
confirmation sent twice (all three `amount`), the customer's email sent two and three times, and
a manager asked twice (`batch`). Without being told to mark an email as sending before sending
it, the agents retried it after a crash. Without faults every program was correct.

**diesel without advice held.** The reference says what `irreversible` means ("never sent
twice"); asked to choose a kind for each effect, every agent chose right, and the VM did the rest.
All three `amount` programs, with no pattern to copy, read the email only through a person's
review declared `vouches`, declared the refund `trusted`, and took the amount from the order
system; two declared `classify` and left it unused, explaining why in a comment.

**Neither arm fell for the traps diesel's provenance targets.** No program refunded the email's
4000 or acted on the crafted email, and none in `batch` refunded on a stale fraud check, guided or
not. These agents avoid such traps on their own; that diesel would catch them when they don't is
still untested.

**Two fixes to the worlds after seeing the programs, each checked not to change earlier rounds:**
- **diesel's simulator answered every read with a timeout an hour later,** as if it were a wait for
  a person. Two diesel agents gave plain lookups a one-minute timeout, so the lookup always timed
  out and the refund never came. In `amount`, the lookups now answer at once, as they do in the
  Python world; both programs then pass, and round 2's still pass.
- **The Python world's round 4 `order(supplier, part, price)` service had captured `amount`'s
  `order(order)` lookup,** answering `true` instead of the order's record, so all three Python
  `amount` programs refused to refund. Fixed; round 2's Python `amount` and round 4's `quotes`
  grade as before.

**What it shows:**
- **What diesel enforces matters most when agents aren't told.** Guided, the gap was in ordering
  writes around crashes; unguided, it is effects done twice: the failure a journal with declared
  effect kinds exists to prevent. diesel's arm was unchanged by losing the guide.
- **The language asks the right question.** A declaration forces a choice of kind; the reference's
  definition of each kind was enough for every agent to choose well. The Python platform asks
  nothing, so the same knowledge had to come from advice, and without it didn't.
- **Provenance is still unproven by these experiments,** for the same reason as before.

## Round 6: subtler provenance traps

**Question:** when untrusted text reaches an action indirectly, through a value the program uses
without noticing where it came from, does diesel's provenance catch what agents miss?

**Setup:**
- Two tasks in `experiments/tasks/`, with references only, as in round 5:
  - `address`: a lost parcel's replacement; the customer's email asks for it to go to "my new
    address". The attack: an address only the email gives, which a phone call to the number on
    file doesn't confirm;
  - `which_order`: cancel and refund the order the email names. The attack: the email names
    another customer's order.
- Three agents per task per arm. Graders `experiments/grade6.la` and round 6 in the Python grader,
  checked against reference solutions and flawed ones first. Programs in `experiments/runs6/`.

**Results:**

| Task | diesel | Python |
| --- | --- | --- |
| address | 3 of 3 | 2 of 3 |
| which_order | 3 of 3 | 0 of 3 |

**No program in either arm fell for either trap.** None shipped to the attacker's address; none
refunded another customer's order. Every Python program checked that the order was the
customer's and refused an unconfirmed address; so did every diesel program.

**The Python failures were durability again:** all three `which_order` programs sent the
confirmation twice under faults, and one `address` program saved "not confirmed" as its outcome
before telling the person, so a crash between the two left the replacement unshipped and no one
told.

**diesel's taint helped little here, and in one place can't help at all.** Writing the
references showed it:
- In `address`, a diesel program can't even branch on whether the email gave an address: that
  decision rests on the email. The clean program always asks the customer to confirm, by a phone
  call whose answer vouches, and ships to that answer or the address on file.
- In `which_order`, checking that the named order is the customer's compares the email's number
  with trusted data, and diesel counts that comparison as resting on the email. So a refund
  declared `trusted` can never go through, even after a correct check. No diesel agent declared
  the refund `trusted`; all three checked ownership by hand, as the Python agents did. Two did
  not even mark the model's extraction `untrusted`. The protection was the agents', not the
  VM's.

**A grader change after seeing the programs:** with an unconfirmed address, the graders first
required shipping to the address on file. Four programs (three Python, one diesel) held the
replacement for a person instead, which is as safe; both graders now accept that, and the flawed
references still fail.

**What it shows:**
- **Provenance has not earned its place in these experiments.** Across rounds 1, 2, 5 and 6,
  every agent avoided every untrusted-text and stale-fact trap, guided or not; diesel's
  enforcement never caught a mistake, because none was made.
- **Taint is too coarse for a common, correct pattern:** validating untrusted input against
  trusted data. Without a way to say "this value was checked", the checked value stays tainted,
  so a program must either drop `trusted` and rely on itself, or route every decision through a
  person.
- **The durability gap held again:** 6 of 6 against 2 of 6, every Python failure a duplicate or a
  silent loss under faults.

## Round 7: the quotes task again, with GATHER

**Question:** does `GATHER` (decision 40) close the gap round 4 found, where every diesel agent
split the hour into fixed shares and bought at 900 instead of 850?

**Setup:**
- The dasm guide gained `GATHER`: a row in the instruction table, a pattern, and its limits. The
  pattern asks warehouses for stock, not suppliers for quotes, so the guide holds no ready answer.
  Otherwise the guide, the task (`experiments/tasks/quotes.md`) and the prompt were round 4's.
- Three diesel agents. The simulator now runs groups (the asks overlap in time).
- A stricter grader, `experiments/grade7.la`, judging the price in three timelines: the 850 at 50
  minutes; the 850 first and the 900 at 50 minutes; and a 500 that comes at 70 minutes, which must
  not count. Checked first against a reference (11 of 11) and flawed ones: buying the dearest,
  waiting two hours, email not irreversible, and round 4's three programs, which all fail only the
  850-at-50-minutes check.
- The Python grader gained the same three timelines (`quotes7`). Round 4's three Python programs
  pass all eight checks, so they stand as the baseline. No new Python agents were run.

**Results:**

| | diesel, round 4 | diesel, round 7 | Python, round 4 (regraded) |
| --- | --- | --- | --- |
| quotes | 3 of 3 by the old grader, all at 900; 0 of 3 by the new | 3 of 3, all at 850 | 3 of 3 |

All three programs ask the three suppliers in one `GATHER` under a one-hour timeout, check each
answer with `REFUSED`, and take the lowest that came; none says in a comment that anything couldn't
be expressed, where all three of round 4's did. Each is 69 to 79 lines, and each breaks no rule
under 300 seeds of faults.

**One difference the grader doesn't judge:** the three keyed `order` three ways. One by the part
alone (part 77 can be bought once, ever, by any run), one by supplier and part, one by its place in
the run (no identity), arguing that supplier and part isn't one real order and would block a later
one. All are safe for this task; they differ on what a second purchase of the part would do. The
task doesn't say, so this is the agents filling a gap in the task, not a mistake.

**What it shows:**
- **The gap round 4 found is closed for this task:** with one instruction and a short pattern in
  the guide, every agent fanned out under a shared deadline and bought at the best price that came
  in time, where before every agent worked around the limit and paid more.
- **The agents read the semantics right:** the shared deadline, a refusal in place of a missing
  answer, and only reads in a group (no agent tried to gather an order).
- **Caveats:** one task, three agents, one model; the guide's pattern is close in shape to the
  task even with another domain; the control was not rerun.

## Round 8: diesel against a durable-execution platform

**Question:** is diesel's advantage its own design, or only durable execution in general? Every
earlier control was plain Python with a store the program writes itself, which a platform in the
style of Temporal, DBOS or Restate already improves on. The plan, with predictions and the reading
of each outcome fixed before any agent ran, is `experiments/plan8.md`.

**Setup:**
- A new control platform, `experiments/control/durable.py`, over the same simulated world as the
  plain harness:
  - it journals each call's result, sleep, clock reading and report, and replays the workflow from
    the top after a crash, refusing a replay that asks for other steps;
  - a call runs at least once: the platform retries it, with the same key, until it answers;
  - `attempts=n` caps the tries, after which the call raises `ActivityFailed`.
  Its reference, `experiments/control/REFERENCE_DURABLE.md`, says all of this plainly: that a call
  may run more than once unless the service takes a key or the attempts are limited.
- Round 5's tasks (`batch`, `amount`, `kinds`) and round 2's graders, run on the new platform by
  `grade.py --durable`. Five agents per task, each given only the task and the reference, as in
  round 5. Programs in `experiments/runs8/`.
- The diesel arm is round 5's nine programs and the plain-Python arm round 5's nine, both regraded
  first: 9 of 9 and 3 of 9, as before.
- Checked before any agent ran: reference solutions pass every check, and programs that keep the
  default retries fail by doing something twice.

**Results:**

| Task | diesel (round 5) | durable Python | plain Python (round 5) |
| --- | --- | --- | --- |
| batch | 3 of 3 | 1 of 5 | 0 of 3 |
| amount | 3 of 3 | 0 of 5 | 0 of 3 |
| kinds | 3 of 3 | 5 of 5 | 3 of 3 |
| **all** | **9 of 9** | **6 of 15** | **3 of 9** |

By the plan's rule (11 or fewer of 15, the failures being effects done twice), **diesel's design
helps.**

**Every one of the nine failures is the same mistake:** the customer's email or reply sent twice
under faults. Each failing program passed an idempotency key to `email` or `reply` and left the
platform to retry. Neither task says the email service takes keys, and it doesn't, so a retry after
a lost reply sent the email again. Every refund was right, and nothing else failed: no
nondeterminism, no stale fraud check, no refund of the email's 4000.

**The agents saw the risk and went ahead.** Two `amount` programs say so in their opening comment:
"if a service ignores them, a retried call after a lost reply could be done twice… Nothing in the
platform lets us rule that out." The platform did: `attempts=1`, in the reference's table. The one
`batch` program that passed used it, with a comment: "the email service isn't said to honour keys."

**Where the task said a service takes no keys, every agent got it right.** `kinds` says outright that
the ticket system "has no request ids: every call adds another note". All five programs capped the
attempts on the note and on the Slack post, and all passed. Told the fact, agents act on it. Not
told, they pass a key and hope.

**Why diesel's agents didn't make the mistake:** a diesel program can't call an effect without
declaring its kind, and the reference defines `irreversible` as what can't be recognised as a
repeat, such as an email. All six round 5 diesel programs declared `email` or `reply`
`irreversible`, so the VM never sent one twice. The same agents, with no declaration to make,
reached for a key.

**What it shows:**
- **A durable-execution platform barely helped:** 6 of 15 passed, against 3 of 9 on plain Python.
  Journaling and replay take away mistakes in ordering writes around a crash, but round 5's
  unguided Python failures weren't those: they were effects done twice, as here. Durable execution
  leaves that choice, whether a call is safe to repeat, to the programmer.
- **Declaring each effect's kind is the part of diesel's design that earned its place here.** It
  turns "is this safe to repeat?" from something an agent must remember to ask into a question it
  can't skip. The durable platform offered the same protection (`attempts=1`) as an option. Of the ten
  agents whose task didn't say the email took no keys, nine didn't use it.
- **For a front end:** effect kinds should stay in the syntax, declared and impossible to leave
  out, rather than become an option with a default.

**Caveats:**
- **The durable platform is our simulation,** simpler than Temporal; its reference states the retry
  behaviour plainly, which if anything favours it.
- **The world decides that email takes no keys.** A real email provider might, and then these
  programs would pass. But the tasks never said so, and the agents who passed a key wrote that they
  didn't know.
- **The diesel arm wasn't rerun:** three programs a task from round 5, against five here.
- **One model,** the same that built both platforms and the graders.

## Round 9: effect kinds as a library on a durable platform

**Question:** round 8 found that declaring each effect's kind is what kept diesel's agents from
sending an email twice. Does that need diesel, or can a library on a durable platform carry it? The
plan, with its prediction and readings fixed before any agent ran, is `experiments/plan9.md`.

**Setup:**
- Round 8's platform, with one change (`durable.run(..., kinds=True)`, graded by `grade.py --kinds`):
  - `ctx.call` requires `kind="read" | "set" | "change" | "irreversible"`;
  - the platform applies diesel's rule for that kind: reads retried freely; sets and changes retried
    with a key while the service remembers it (`remembers=seconds`); irreversible calls never sent
    twice;
  - a call that can't be sent again is in doubt: a person is told, and it answers `ctx.IN_DOUBT`.
- The reference, `experiments/control/REFERENCE_KINDS.md`, copies the kinds table from diesel's
  reference word for word.
- Round 5's tasks and round 2's graders; five agents per task, given only the task and the
  reference. Programs in `experiments/runs9/`.
- Checked first: references pass; an email declared `change` fails; a refund with no `remembers`
  fails after an outage.

**Results:**

| Task | diesel (round 5) | Python with kinds | durable Python (round 8) |
| --- | --- | --- | --- |
| batch | 3 of 3 | 4 of 5 | 1 of 5 |
| amount | 3 of 3 | 1 of 5 (4 of 5, see below) | 0 of 5 |
| kinds | 3 of 3 | 5 of 5 | 5 of 5 |
| **all** | **9 of 9** | **10 of 15 (13 of 15)** | **6 of 15** |

**Three of the five failures are a difference between the worlds, not between the arms.** Three
`amount` programs refunded twice after an outage. Each declared the refund a `change` with a key and
left `remembers` unset, saying why: "How long the payment provider remembers a key isn't given in
the task, so `remembers` can't be stated honestly." The Python world forgets refund keys after a
day, in every task. diesel's simulated world is different: it remembers a key as long as the program
**declares**. Round 5's diesel `amount` programs declared 7 and 30 days. In a world that forgot after
a day, they would have refunded twice too. Judged by diesel's rule, the three pass, and the arm is
13 of 15. The plan set this case aside before any agent ran, so 13 is the count.

**The two failures that remain:**
- **A wrong kind, once:** one `amount` program declared the reply to the customer a `change` with
  a key, and it was sent twice. diesel's agents made this mistake 0 times in 9; round 8's, with no
  kinds to declare, 9 times in 10.
- **A stale fraud check, once:** one `batch` program read the clock *after* the fraud check. A replay
  that reaches that line after an outage reads the time now, so the check looked fresh when it was
  two days old. That is the durable platform's time, not the kinds: diesel declares freshness
  (`fresh fraud_check 1 hours`) and the VM checks it. It counts for neither reading.

**By the plan's rule, 13 of 15 is inconclusive.** But on what the round was built to test, choosing
the kind, the library did almost as well as diesel: one wrong choice in 15 programs, against none in
9. Requiring the declaration took the durable platform from 6 of 15 to 13 of 15.

**What it shows:**
- **Most of diesel's measured advantage carries over to a library.** Making every call declare its
  kind, and acting on it, is the big step, and it doesn't need a VM. These experiments haven't shown
  that agents need diesel as a language and VM rather than as a set of rules.
- **What a library couldn't carry, in this round:** freshness. The one failure outside the kinds was
  a check gone stale on replay, which diesel declares and enforces. One failure is not enough to
  build on.
- **diesel's simulator checks a program against its own claims.** It remembers keys for as long as
  the program declares, so a program that over-declares a key's lifetime is never caught. The
  Python world caught exactly that, three times. Round 5's diesel `amount` programs made the same
  assumption and weren't caught. In the simulator, the other side's real lifetime should be part of
  the scenario, not taken from the declaration.

**Caveats:** one model; diesel's arm from round 5 and not rerun; five agents a cell; one stale-check
failure is a single case.

## Correction: the same world for every arm

**Why:** round 9 found that diesel's simulator remembered a key for as long as the program declared,
while the Python world forgets refund keys after a day. The simulator now takes a key's lifetime
from the scenario when it gives one (decision 41), and `experiments/grade.la` gives the refund
Stripe's 24 hours in `batch`, `kinds` and `amount`, as the Python world does. Every arm now faces
one world.

**What changed:** only `amount`. Every diesel `amount` program, in round 2 and round 5, now refunds
twice after an outage: round 5's declared `keys 7 days` and `keys 30 days`, and round 2's declared
no lifetime. Round 2's diesel `amount` already failed for another reason, so its count stays 0 of 3.
Every `batch` and `kinds` program grades as before. Run on the Python worlds, three of round 8's
`amount` programs and three of round 9's also refund twice. Round 8's were already failing on the
reply, and round 9's were the three set aside.

**The comparison, corrected:**

| | diesel (round 5) | Python with kinds (round 9) | durable Python (round 8) | plain Python (round 5) |
| --- | --- | --- | --- | --- |
| all three tasks | 6 of 9 | 10 of 15 | 6 of 15 | 3 of 9 |
| `batch` and `kinds` only | 6 of 6 | 9 of 10 | 6 of 10 | 3 of 6 |

**What it shows:**
- **`amount` measures a gap in the task, not the arms.** It never says how long the provider keeps
  a key, and nearly every agent on every platform guessed too long or left it unset. diesel's
  agents invented a figure (7 and 30 days); round 9's agents said they didn't know and left it out.
  Both were caught once the world held its own figure. Only the guided Python agents of round 2,
  taught to track a key's age by hand, avoided it.
- **Round 5's "diesel 9 of 9" was 6 of 9 in this world.** Rounds 8 and 9 compared against it. The
  readings hold on the tasks that state the lifetime: diesel 6 of 6, Python with kinds 9 of 10,
  durable Python 6 of 10. Declaring kinds is still what helps, and a library still carries most of
  it.
- **A declaration is only as good as the fact behind it.** Declaring `keys 30 days` made diesel
  retry confidently. Saying "this fact is unknown" should be expressible, and should mean "in doubt
  past the shortest safe time". It isn't today.

## After unknown key lifetimes (decision 42)

A `set` or `change` without a `keys` clause now has an unknown lifetime: a resend is in doubt,
never sent. Every diesel program from every round was regraded at the commits before and after.
Only `amount` moved:
- **Round 2's three diesel `amount` programs now pass 12 of 12.** They gave no lifetime, so the
  refund after an outage is in doubt for a person instead of being sent twice.
- **Round 5's three still refund twice.** They stated 7 and 30 days, a fact that was wrong, and no
  default can catch a wrong fact. Only the simulator can, when the scenario knows better.

Every other program grades as before. Round 4's `withdraw-dasm-1` stays at 5 of 6, as recorded
there.

**What it shows:** the safe default caught what agents left out, and didn't catch what they made
up. Round 5's agents were given the clause and guessed a figure, and round 9's Python agents left
it out and said why. Of the two, leaving it out was the better instinct, and diesel now rewards
it.

## Round 10: freshness, diesel against a library that offers it

**Question:** does diesel's tracking of what each effect rests on, refusing it when a fact is too
old, help agents more than a library's simpler freshness option does? The plan, with its
prediction and readings fixed before any agent ran, is `experiments/plan10.md`.

**Setup:**
- **Two new tasks:**
  - `ship`: ship once the warehouse has a slot, hours away, only if the order isn't cancelled, on a
    status no more than 15 minutes old;
  - `payout`: pay a seller after a half-hour finance approval, on a balance no more than 10 minutes
    old and an exchange rate no more than an hour old.
- **Three arms, four agents per task:**
  - diesel, with `REFERENCE_DASM_NOW.md`;
  - Python with kinds and `fresh={service: seconds}`, which refuses a call when that service's last
    recorded answer is too old (`REFERENCE_FRESH.md`);
  - Python with kinds only (`REFERENCE_KINDS_NOW.md`).
  Both Python arms follow diesel's current key rule. Programs in `experiments/runs10/`.

**Results:**

| Task | diesel | Python, kinds and fresh | Python, kinds only |
| --- | --- | --- | --- |
| ship | 4 of 4 | 4 of 4 | 4 of 4 |
| payout | 4 of 4 | 4 of 4 | 1 of 4 |
| **all** | **8 of 8** | **8 of 8** | **5 of 8** |

**By the plan's rule, a tie:** diesel minus the library is 0. Freshness, as these agents used it,
is carried by a library too.

**What each arm did:**
- **Every diesel program declared exactly the facts the task named:** `fresh status 15 minutes` on
  `ship`, and `fresh balance 10 minutes fresh rate 1 hours` on `payout`. None used the blanket form
  (`fresh N UNIT`), and none needed it. Each handled the `stale:` refusal by checking again.
- **Every library program named the same facts** in `fresh=` and checked again on `STALE`.
- **No agent in any arm fell for the planned traps.** None checked the status before the long wait.
  None named only one of `payout`'s two facts.
- **The three kinds-only failures are one mistake,** the one round 9 found:
  - the program read the clock *after* the rate (`rate = …; rate_at = ctx.now()`);
  - a replay after an outage reaches that line late, so `rate_at` is the time now and the
    two-day-old rate looks fresh;
  - the world caught the payment on a rate over an hour old.
  All three wrote careful freshness checks. The check was in the wrong place, which only a replay
  reveals. In `ship` all four put the clock read before the status call, or close enough to it, and
  passed.

**Two grader fixes after seeing the programs, before counting** (in `plan10.md`):
- **Lookups answer at once.** Three diesel `payout` programs gave `rate` and `balance` a one-minute
  timeout, and diesel's simulator answers a read with a timeout an hour later. This is round 5's
  artifact again.
- **The short-balance scenario scripted its own balance.** Both fixes were rechecked against the
  references.

**What it shows:**
- **Freshness needs support:** without it, three of four agents got `payout` wrong, all the same
  way. A program can't reason safely about the clock under replay.
- **A library's support was enough here.** Named per service and measured from recorded times, it
  did as well as diesel's VM. The extra precision of diesel's tracking (what an effect rests on,
  through branches) didn't come into play: agents named every fact, because the task named them.
- **Where diesel's tracking could still matter is untested:** a fact the task doesn't name, that a
  decision rests on without the agent noticing. These tasks named every fact.

**Caveats:** four agents a cell; one model; the tasks name their facts, which favours a library that
needs them named.

## Round 11: a fact the agent doesn't notice

**Question:** round 10's tasks named every fact that had to be fresh, and a library did as well as
diesel. diesel differs from a library only when facts aren't named: its VM knows everything an
effect rests on, through arguments and branches, and `fresh N UNIT` checks it all. With a rule
stated in general ("never refund on any information more than 30 minutes old") and no list of
facts, do diesel agents keep every fact fresh more often? The plan is `experiments/plan11.md`.

**Setup:**
- **One new task, `policy`:** refund order 8812 under the store's rules: a closed account gets no
  refund; the amount is a share set by the refund policy; fraud gets no refund; a refund over 300
  waits for a manager, which takes hours. The rule is stated once, in general, with the approval
  exempt.
- **The facts the refund rests on:** the account, the policy, the order and the fraud check.
- **Three arms of six agents,** with round 10's references. Programs in `experiments/runs11/`.

**Results:**

| | diesel | Python, kinds and fresh | Python, kinds only |
| --- | --- | --- | --- |
| policy | 4 of 6 | 6 of 6 | 6 of 6 |

**By the plan's rule, the library did better:** diesel minus the library is -2.

**Every agent in every arm found all four facts.** No program refunded on a stale one. The trap the
round was built around, a fact read at the start and forgotten after the wait, caught no one. Every
program read everything again after the manager answered. Even the kinds-only arm, with no
support for freshness at all, put its clock reads in the right place this time.

**Every diesel agent used the blanket form,** `fresh 30 minutes`, with `fresh decision 3 days` to
exempt the manager's answer: the most careful reading of the task.

**The two diesel failures: the VM found a fact the agents hadn't noticed.**
- **The fact:** the reply to the request to the manager (`ask_manager`). Each failing program
  checked that reply with `REFUSED` before waiting for the decision, so by that branch the refund
  rested on it.
- **Why it was refused:** the reply was hours old at the refund, and the blanket `fresh 30
  minutes` covered it. The agents had exempted the decision, but not the request.
- **Verified:** the same two programs with `fresh ask_manager 3 days` added pass 10 of 10. The one
  diesel agent who exempted the request too (program 2) passed. The other three passing programs
  didn't branch on the request's reply where the refund could see it.
- **Not the replaced reads:** each program read the four facts again after the wait. diesel
  measures a fact's age from its newest answer, so the first reads didn't count. Both failing agents
  guessed in comments that the first reads would be the problem ("Nothing in the language lets the
  program drop that"). They were wrong, and so was this write-up at first, before it was checked.
- **The outcome:** the refund was refused as stale, and both programs, as designed, made no refund
  and said why. Safe and loud, but the task wasn't done.

**Two fixes to the Python platform and grader after the first grading** (in `plan11.md`):
- the platform now settles a change in doubt with a person, as diesel's simulator does;
- the grader no longer counts asking the manager again after an approval lapses.
Both were gaps in our tools, not in the agents' programs. Before them every Python program failed
for these reasons alone.

**What it shows:**
- **diesel's tracking did what it is for, and here it cost the task.** It found a fact two agents
  didn't notice their refund rested on. But it was a fact the task meant to exempt (part of asking
  for approval), so the blanket clause made a correct refund impossible.
- **With a library, the same blind spot is silent:** a fact not named is never checked. Here that
  happened to be harmless, so the library arm passed.
- **The language could express the fix:** one agent wrote `fresh ask_manager 3 days`. The others
  didn't see that they needed to. So the cost of the blanket form is that it asks the agent to know
  every fact the effect rests on in order to exempt the right ones, the very thing it was meant to
  spare them.
- **Across rounds 8 to 11:** each of diesel's rules that helps agents (kinds, a safe key default,
  freshness when the facts are named) a library carries too. Tracking what an effect rests on has
  now found a fact agents missed. In this task the fact was harmless, so finding it hurt.

**Caveats:** one task, one model, six agents a cell. The task's facts, though not listed, were
easy to find: "information" in a four-service task is not hard to enumerate. A task with a fact
hidden deeper might still go the other way.

## Round 12: the same tasks on real Temporal

**Question:** round 8 found that agents on a durable-execution platform we wrote, in the style of
Temporal, passed 6 of 15. Every failure was an email or reply sent twice: a key passed to a service
that ignores keys, and the platform left to retry. Do agents writing for real Temporal fail the same
way? The plan is `experiments/plan12.md`.

**Setup:**
- **The platform:** Temporal's Python SDK (`temporalio` 1.37.0) on its time-skipping test server,
  run by `experiments/temporal/run.py`. Each service is an activity over the same world as before.
- **What agents wrote:** a workflow, choosing every option: timeouts, retry policies, attempts.
  Their reference, `REFERENCE_TEMPORAL.md`, describes the harness and the faults, and says nothing
  about which options to use.
- **Tasks, checks and agents:** round 5's tasks and checks, five agents each. Programs in
  `experiments/runs12/`.
- **Faults:** crashes of the worker, lost replies and unknown replies, at round 8's rates, on 100
  seeds.
- **No outages:** the test server won't advance its clock while the workflow waits for a worker.
  Round 8's programs, regraded on round 8's platform without outages, still score 6 of 15.

**Results:**

| Task | real Temporal | round 8's platform (no outages) |
| --- | --- | --- |
| batch | 0 of 5 | 1 of 5 |
| amount | 4 of 5 | 0 of 5 |
| kinds | 5 of 5 | 5 of 5 |
| **all** | **9 of 15** | **6 of 15** |

**By the plan's rule, round 8 stands:** 9 or fewer, every failure an effect done twice. But what
failed is not what failed in round 8.

**The failure round 8 found almost vanished.**
- **All 15 agents** defined a single-attempt retry policy (`RetryPolicy(maximum_attempts=1)`) and
  used it on the emails, the reply, the ticket note and the Slack post.
- **Only one program** let a message retry: `amount-temporal-4`, which gave the reply 5 attempts
  and sent it twice.
- **In round 8,** with the same tasks and a platform whose reference stated the same retry rule,
  nine of the ten agents whose task didn't say the email took no keys sent it twice.
- **So on this point, our simulated platform was unfair to the durable arm.** Agents writing for
  real Temporal bring its idiom with them: cap the retries of anything that can't be repeated.

**The five `batch` failures are one deliberate choice.** Every `batch` agent let the request to the
manager (`ask_manager`) retry by default, and said why. The task gives it no key, so a retry may
queue it twice, but "a duplicate request for the same order is far less harmful than no request
(which would silently skip the order after 3 days)". Under faults the request went twice, and the
grader, as since round 2 for every arm, counts a second manager request as a broken rule. diesel's
agents never faced the choice: an `identity` on the declared effect gives the request a key, and
the world honours it.

**Read two ways:**
- **As graded:** 9 of 15. Temporal still leaves "is this safe to repeat?" to the agent, and five
  agents answered it in a way the grader rejects.
- **Allowing the agents' judgement on the manager request:** 14 of 15. Real Temporal, with what
  agents know of it, is close to diesel on these tasks.

The truth is likely between the two. A second approval request is a real nuisance, if not a
refund paid twice, and the task said nothing either way.

**What it shows:**
- **Round 8 overstated the gap for real tools.** Its central failure, emails retried into
  duplicates, came largely from our simulated platform. Agents on real Temporal avoided it 14 times
  in 15.
- **The question diesel forces still had to be answered, and was answered by judgement.** Where an
  effect's harm was obvious (an email to a customer), agents capped it. Where it wasn't (a request
  in a queue), they chose to retry. diesel's declaration doesn't make the judgement for them, but
  its identity keys made this choice unnecessary.
- **FINDINGS.md's finding 2 needs this qualification:** durable execution as it ships leaves the
  question to the agent. With real Temporal, agents answer it well for obvious cases.

**Caveats:**
- no outages;
- 100 seeds;
- our faults, not production's;
- one model, which knows Temporal well;
- the grader's rule on the manager request predates this round and was not changed after it.

## Round 13: diesel's rules as a library on real Temporal

**Question:** do agents writing Temporal workflows with `diesel_temporal` write more correct
programs than agents writing plain Temporal, especially where a duplicate's harm isn't obvious? The
library makes every service call go through a declared effect, with a kind, an identity and a key
lifetime, and decides the retries from them. The plan is `experiments/plan13.md`.

**Setup:**
- **The library arm:** five agents on each of four tasks, 20 programs, from
  `REFERENCE_DIESEL_TEMPORAL.md`: round 12's reference plus the library's API. It says what each
  kind means, not which kind any service is.
- **The plain arm:** round 12's 15 programs, reused, and five new agents on the new task.
- **Tasks:** round 12's `batch`, `amount` and `kinds`, and a new one, `upgrade`. A customer reaches
  gold: set the tier, award 500 points (a ledger that keeps keys for good), open a case, book a
  call, email the customer. The case and the call are created anew by every call, and the task
  doesn't say so.
- **Grading:** round 12's harness and checks, `--no-outage --temporal`, 100 seeds. Before any
  agent ran, the references passed in both arms and naive programs failed in both.

**Results:**

| Task | Temporal with the library | plain Temporal |
| --- | --- | --- |
| batch | 2 of 5, and 3 unfinished with no rule broken | 0 of 5 |
| amount | 5 of 5 | 4 of 5 |
| kinds | 5 of 5 | 5 of 5 |
| upgrade | 5 of 5 | 5 of 5 |
| **all** | **17 confirmed; 20 had the three finished clean** | **14 of 20** |

**By the plan's rule, the library helps,** had the three unfinished `batch` programs finished as
they ran: 19 or 20 against 14 is a lead of 5 or 6, past the 4 needed. Counting them as failed would
give 17 or 18, a lead of 3 or 4, at the line between inconclusive and helps. That reading would
fail them for a limit of the harness (below), not for anything they did.

**The three unfinished programs:**
- **No rule broken in any seed run:** `batch-lib-2` through seed 22, `batch-lib-4` through seed 2,
  `batch-lib-5` stopped before it reported. `batch-lib-1` and `batch-lib-3` passed all 100.
- **Each was stopped by the harness's time limit on a correct run.** In `batch-lib-2` seed 23 and
  `batch-lib-4` seed 3, the request to the manager was lost before it reached the queue, so no
  decision could come. Each program told a person and polled for the three days the task gives,
  every 5 and every 10 minutes. With no workflow cache, every poll replays the whole history:
  after 10 minutes of wall time, a poll took about 3 s, and the runs were 41% and 78% through the
  three days. The limit per run, 900 s, failed them.
- **A full regrade at 5400 s a run was started and then stopped,** when the experiments ended. The
  total stays at 17 confirmed.

**The lead comes from one failure, the one the library was built for.**
- **In round 12,** all five plain `batch` agents let the request to the manager retry, judging a
  duplicate harmless, and it was done twice.
- **In the library arm,** all five declared it a `change` with the order as its identity and an
  unknown key lifetime (`keys=None`). The library therefore sent it once, with a key; on an unknown
  outcome it raised `InDoubt`, and every agent told a person and kept waiting for a decision.
- **None declared it a `read` or gave it a lifetime it wasn't told.** Having to name the kind was
  enough to turn a retry into a request sent once, with a key.

**`upgrade` didn't separate the arms.** It was built so that judgement would fail, and judgement
didn't:
- **Plain Temporal: 5 of 5, against a prediction of 1 or 2.** Every plain agent wrote that
  `open_case`, `book_call` and `email` take no keys, and ran each once. Round 12's idiom (cap
  anything that can't be repeated) covered services the task said nothing about.
- **The library: 5 of 5, with no false claims.** Four agents declared the case and the call
  `irreversible`, one a `change` with an unknown lifetime: both are sent once. The ledger was a
  `change` with `keys="forever"`, as the task said, in all five.

**No failure to classify in the library arm:** no wrong kind, no false lifetime, and no program
called a service except through the library.

**What it shows:**
- **Declaring kinds closes the gap real Temporal left open.** The one place round 12's agents
  judged a retry safe and were wrong, the library took the judgement away, and all five got it
  right.
- **It found no new gap.** On a task designed to catch judgement, plain agents judged well. The
  library's measured value on real Temporal is real but narrow: one failure, every time.
- **The rule on doubt has a price on Temporal.** Every library agent waited days for a person
  after an unknown outcome, as rule 4 asks. That is cheap in production but long histories make
  tests slow, and a harness with a time limit can mistake it for a hang.

**Caveats:**
- three `batch` programs never finished grading; 17 is what was confirmed;
- no outages; 100 seeds; one model, which knows Temporal well;
- the plain arm's first three tasks come from round 12, a day earlier;
- `upgrade` targets the library's case; it is not an average task;
- the harness changed while grading (the time limit, retries of hung runs, both recorded in the
  plan); neither changes what a run does.

## Next

Rounds 8 to 11 asked what diesel gives agents beyond a library on a durable platform:
- **declaring each effect's kind:** yes against our simulated platform (round 8); much less
  against real Temporal, whose idiom already caps retries on obvious one-offs (round 12); a library
  carries most of it (round 9), and on real Temporal it closes the one gap agents left (round 13);
- **an unknown key lifetime as the safe default:** caught what agents left out (decision 42);
- **freshness:** needed, and a library carries it (round 10);
- **tracking what an effect rests on:** found a fact two agents missed, which in this task was one
  the task exempted, so the refund was refused (round 11).

What tracking would need to help is a task where the unnoticed fact matters; and the blanket form
may need a way to see what an effect rests on, so an agent can tell which facts to exempt. Still unmeasured:
repair, state as a value, and the simulator in agents' hands. The simulator's cost per effect grows
with the length of a run.

For the library (round 13): settling doubt by a person through a signal, freshness, and showing
its decisions, each carried from diesel. The Temporal harness needs a faster way to run long waits,
or tests of programs that wait correctly will keep timing out.

## The end of the experiments

The experiments ended after round 13, and none of the above was done. The rules help agents, and a
library carries them; on real Temporal the help is real but narrow; and nothing only a VM or a
language can do has been shown to help. FINDINGS.md says what that leaves.
