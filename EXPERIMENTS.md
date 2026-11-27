# EXPERIMENTS — diesel

Experiments that test whether diesel helps agents write correct durable programs. Each round
records its setup, its results and what they do and don't show. The materials live in
`experiments/`.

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

## Next

Run more agents per cell, on tasks written after this fix, before reading anything into totals.
