# RULES — what a durable platform must make an agent say

The rules that, in twelve rounds of experiments, made agents write durable programs that hold up
under crashes, lost replies and outages. They are stated for any platform: diesel enforces them in
its VM and journal, and a library over a durable-execution platform such as Temporal can enforce
them at each call. Each rule gives what it requires, why, and the evidence (rounds in
`EXPERIMENTS.md`, summarised in `FINDINGS.md`).

**MUST** and **SHOULD** are used as in RFC 2119. A platform that carries these rules is called
*the platform*, and the code an agent writes *the program*. An **effect** is any call that touches
the world: a refund, an email, a lookup, a request to a person.

## 1. Every effect declares its kind

The program MUST say, for every effect, which of four kinds it is. The platform MUST refuse an
effect with no kind, or with another word, before it is sent.

| Kind | What it does to the world | After a lost or unknown reply, the platform |
| --- | --- | --- |
| `read` | changes nothing | asks again |
| `set` | writes a value | sends again with the same key, within the key's lifetime (rule 3) |
| `change` | changes by an amount, or creates something | sends again with the same key, within the key's lifetime; never without a key |
| `irreversible` | can't be recognised as a repeat | never sends it again: it is in doubt (rule 4) |

The platform, not the program, MUST decide whether to send an effect again, from its kind.

**Why:** the question that decides whether a retry is safe is "what does this do to the world?" A
platform that retries by default and lets the program opt out leaves that question to the agent's
memory, and agents skip it when nothing asks.

**Evidence:**
- **Round 8:** on a durable platform that retried by default, 9 of the 10 agents whose task didn't
  say the email ignored keys sent it twice.
- **Round 9:** requiring a kind took the same platform from 6 of 15 to 13 of 15.
- **Round 5:** unguided diesel agents chose every kind correctly.
- **Round 12:** on real Temporal, agents capped retries on obvious one-offs such as emails, but let
  a less obvious one (a request to a manager) retry and do it twice.

## 2. An effect that writes declares its identity, and the key comes from it

A `set` or `change` SHOULD declare its identity: the arguments that make two uses of it the same
real-world act ("one refund per order": the order). The platform MUST derive the effect's
idempotency key from the effect's name and the identity's values, the same in every run and every
retry, and send it with every attempt. Without an identity, the key MUST still be the same for every
retry of one use, such as the run and the effect's place in it.

**Why:** agents asked to make a key build them inconsistently, and leave them off services they
believe don't take keys. A key derived from a declared identity is always there and always
the same.

**Evidence:**
- **Round 7:** three agents keyed the same order three different ways.
- **Round 12:** every `batch` agent left the manager request unkeyed and retried it, so it was
  done twice. diesel's agents declared an identity, the key followed, and the duplicate was
  absorbed.
- **Round 3:** agents reasoned about identity correctly when asked to declare it.

## 3. A key's lifetime is declared, and an unknown one is never trusted

A `set` or `change` MAY declare how long the other side remembers its key, or that it remembers it
for ever. The platform MUST NOT send an effect again past its key's lifetime: it is in doubt
instead. **When the lifetime isn't declared, it is unknown, and the platform MUST NOT send the
effect again after an unknown outcome at all:** it is in doubt.

**Why:** an outage can outlast a provider's memory of a key. A retry after that is a new request,
and does the effect twice. Silence about a lifetime used to be read as "for ever", the one reading
that can do this.

**Evidence:**
- **Round 9 and the correction that followed:** agents on every platform guessed lifetimes, too
  long or not at all. Refunds were paid twice after outages.
- **The rule took effect in diesel (decision 42):** it turned the programs that stated no lifetime
  into passes.
- **What it can't do:** it doesn't catch a lifetime stated wrongly. Only a test world that knows
  the real figure does (rule 8).

## 4. An effect in doubt goes to a person, by its key

When the platform can't send an effect again (an `irreversible` effect with an unknown outcome, or
a `set` or `change` past or without a known key lifetime), the effect is **in doubt**. The platform
MUST tell a person, naming the effect and its key, and MUST NOT guess:
- **For a `set` or `change`,** the run waits for the person to say whether it was done.
- **For an `irreversible` effect,** the program MAY instead declare that a doubtful one counts as
  not sent (diesel's `doubt skip`, for effects where missing one is better than sending two). The
  program then receives an "in doubt" answer and goes on.

**Why:** the platform can't know, and the world did what it did. Guessing either way does the
effect twice or loses it silently.

**Evidence:**
- **Rounds 2 and 3:** plain Python's failures that lost a step lost the "tell a person" step too.
- **Round 11:** a platform that only *reported* a change in doubt, with no one settling it, left
  every program waiting for ever.

## 5. Facts an effect rests on are fresh enough, by recorded time

An effect MAY declare how old the facts it acts on may be. The platform MUST refuse to send it when
a fact is older than that, and MUST measure the age from when the fact's answer was **recorded** to
when the effect is **decided**, never from a clock read in the program's code. A refused effect
answers "stale", and the program decides what to do, typically to check again.

A platform SHOULD let the program name each fact (`balance`: 10 minutes). It MAY, as diesel does,
track which facts an effect rests on and offer one limit for all of them. If it does, it SHOULD
show the program which facts those are (rule 7).

**Why:** a fact checked before a long wait, or before an outage, is stale when acted on. A program
can't measure this itself under replay: a clock read after the fact, replayed two days later, makes
the fact look new.

**Evidence:**
- **Round 10:** without platform support, 3 of 4 agents paid on a stale exchange rate, all by
  reading the clock after the fact. With named freshness, 8 of 8 passed.
- **Round 9:** the one failure outside the kinds was the same mistake.
- **Round 11:** blanket tracking refused a correct refund over a fact the agents didn't know it
  rested on.

## 6. Time comes from the platform's record

The program MUST take the time only from the platform's clock, recorded so that a replay sees the
time the first run saw. Durations that matter (deadlines, ages) SHOULD be declared to the platform
(timeouts on waits, rule 5's freshness) rather than computed in the program.

**Why:** the same replay trap as rule 5, for every duration a program computes.

**Evidence:** rounds 9 and 10, as above.

## 7. The platform shows what it decided

When the platform refuses or holds an effect (no kind, stale, in doubt, past a key's lifetime), it
MUST say which rule and which fact or key. Where it tracks what an effect rests on, it SHOULD be
able to list those facts before the program runs.

**Why:** an agent can correct only what it can see. In round 11, two agents could not see that
their refund rested on the reply to their approval request.

**Evidence:**
- **Round 11.**
- **Round 2:** diesel's refusals named the rule and the fact (`refused: untrusted: it rests on
  inbox`), which is how the cause was found.
- Showing tracked facts ahead of time is OPEN in `DECISIONS.md`.

## 8. A program is tested against a world that knows better than it does

The platform SHOULD come with a simulator that runs a program under seeded crashes, lost and
unknown replies, and outages. The simulated world's facts (how long a service keeps keys, when a
person answers) MUST come from the scenario, never from the program's own declarations.

**Why:** a test that believes the program's claims can't catch a wrong one.

**Evidence:**
- **Round 9's correction:** diesel's simulator believed declared key lifetimes and passed programs
  that would have refunded twice.
- **Decision 41** fixed it.

## Not rules, and why

- **Provenance (untrusted text, vouching, taint):** in four rounds no agent fell for a trap, so the
  enforcement never caught a mistake. Taint twice blocked correct programs (rounds 2, 6). It stays
  in diesel as an experiment, not as a rule.
- **Precise tracking of what an effect rests on, as a requirement:** it is allowed (rule 5), not
  required. It found an unnoticed fact once, and that cost a correct program.
- **Repair of live runs, and state as a value:** untested on agents.

## Changing these rules

A rule is added, changed or removed only with an experiment behind it, recorded in `EXPERIMENTS.md`
and decided in `DECISIONS.md`. diesel is where a rule is tried first.
