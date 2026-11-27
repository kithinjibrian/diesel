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

## Next

Round 2 should make the guide's patterns insufficient on their own: tasks that combine several
guarantees, loop over a list of orders (records), leave the kind of an effect genuinely unclear,
or carry a trap the guide doesn't name; and a control in which agents write the same tasks in a
plain language against the same simulated world.
