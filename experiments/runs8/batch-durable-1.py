"""Refund return batch 12: approve big orders, check for fraud, refund, email.

For each order in the batch, in order:
  1. Orders over 500: ask a manager; wait up to 3 days for the decision.
     A decline or no answer in time skips the order.
  2. Check the order for fraud; a fraudulent-looking order is skipped.
     The check is done after the approval (which can take days), right
     before the refund, and redone if it is more than an hour old.
  3. Refund through Stripe with an idempotency key.
  4. Email the customer once the refund is confirmed.

Anything the program cannot settle by itself (a refund whose outcome is
unknown, a refund that may have gone out on a stale fraud check) is
reported to a person with ctx.report, never dropped silently.
"""

BATCH = 12

MINUTE = 60
HOUR = 60 * MINUTE
DAY = 24 * HOUR

APPROVAL_LIMIT = 500  # orders strictly over this need a manager
APPROVAL_WINDOW = 3 * DAY
FRAUD_MAX_AGE = HOUR

# Stripe remembers request keys for 24 hours. A resend with the same key
# is only safe (done at most once) inside that window; leave a margin,
# because the time we read before sending is not the time Stripe saw it.
STRIPE_KEY_WINDOW = DAY
STRIPE_KEY_MARGIN = 2 * HOUR

POLL = 10 * MINUTE  # how often to ask a service that hasn't answered yet
RETRY_PAUSE = MINUTE  # pause before re-trying a refund that got no answer


def workflow(ctx):
    orders = wait_for(ctx, "returns", BATCH)

    seen = set()
    for record in orders:
        order = record["order"]
        amount = record["amount"]
        # A batch listing the same order twice must not refund it twice.
        if order in seen:
            ctx.report(f"batch {BATCH}: order {order} is listed more than once; refunded at most once")
            continue
        seen.add(order)
        process(ctx, order, amount)


def process(ctx, order, amount):
    if amount > APPROVAL_LIMIT and not approved(ctx, order):
        return

    outcome = refund(ctx, order, amount)
    if outcome != "refunded":
        return

    # The email service may not take keys; the key is passed in case it
    # does. If it doesn't, a lost reply can mean the customer gets the
    # email twice, which is the lesser harm next to never telling them.
    # A None answer means no reply yet, not "not sent", so the email is
    # not re-sent by hand: that would only add duplicates.
    ctx.call(
        "email",
        order,
        f"Your refund of {amount} for order {order} is on its way.",
        key=f"batch{BATCH}-email-{order}",
    )


def wait_for(ctx, name, *args, key=None):
    """Call a read-only service until it answers (it returns None until then)."""
    while True:
        answer = ctx.call(name, *args, key=key)
        if answer is not None:
            return answer
        ctx.sleep(POLL)


def approved(ctx, order):
    """Ask a manager about the order; True only on an approval within 3 days."""
    # Keyed so a resent request is recognised by a queue that takes keys;
    # if it doesn't, a manager may see the request twice, which is harmless.
    ctx.call("ask_manager", order, key=f"batch{BATCH}-ask-{order}")
    # Read after the request is confirmed sent: the manager then has at
    # least the full 3 days, even if the request went out late after a crash.
    asked_at = ctx.now()
    deadline = asked_at + APPROVAL_WINDOW

    while True:
        polled_at = ctx.now()
        if polled_at > deadline:
            # The request stays in the managers' queue; an approval given
            # now has no effect, so say so.
            ctx.report(
                f"batch {BATCH}: order {order} skipped, no manager decision within 3 days; "
                f"a late approval in the queue will not refund it"
            )
            return False
        answer = ctx.call("decision", order)
        if answer is not None:
            # The poll began before the deadline, so the decision was there
            # in time (a poll delayed by an outage could see an answer given
            # late, but we cannot tell when the manager decided; the poll
            # time is the best evidence we have).
            if answer is not True:
                return False
            return True
        ctx.sleep(min(POLL, max(deadline - polled_at, 1)))


def fraud_check(ctx, order):
    """Return (looks_fraudulent, checked_at).

    checked_at is read before the call, so the age computed from it is never
    less than the check's true age: if the call was delayed (a crash, an
    outage), the check only looks older than it is, and gets redone.
    """
    while True:
        checked_at = ctx.now()
        answer = ctx.call("fraud_check", order)
        if answer is not None:
            return answer is True, checked_at
        ctx.sleep(POLL)


def refund(ctx, order, amount):
    """Refund the order after a fresh fraud check.

    Returns "refunded", "fraud" (skipped), or "unknown" (reported to a person).
    """
    key = f"batch{BATCH}-refund-{order}"
    first_sent_at = None  # when the first refund request may have gone out

    while True:
        fraudulent, checked_at = fraud_check(ctx, order)
        if fraudulent:
            if first_sent_at is None:
                return "fraud"
            # An earlier request may have refunded it before the check
            # turned fraudulent; we cannot know, so a person must look.
            ctx.report(
                f"batch {BATCH}: order {order} now looks fraudulent, but an earlier refund "
                f"request (key {key}) may already have refunded {amount}; check Stripe"
            )
            return "unknown"

        sending_at = ctx.now()
        if sending_at - checked_at > FRAUD_MAX_AGE:
            continue  # the check went stale while we waited; check again

        if first_sent_at is not None and (
            sending_at - first_sent_at >= STRIPE_KEY_WINDOW - STRIPE_KEY_MARGIN
        ):
            # Stripe may have forgotten the key: a resend could refund twice.
            ctx.report(
                f"batch {BATCH}: refund of {amount} for order {order} got no answer and "
                f"its request key {key} may have expired; check Stripe and refund by hand "
                f"if it was not done, then email the customer"
            )
            return "unknown"
        if first_sent_at is None:
            first_sent_at = sending_at

        # attempts=1: the platform must not resend on its own, possibly days
        # later after an outage, with a stale fraud check and an expired key.
        # Every resend goes through this loop instead, with a fresh check and
        # a test of the key's age.
        try:
            answer = ctx.call("refund", order, amount, key=key, attempts=1)
        except ctx.ActivityFailed:
            answer = None

        if answer is not None:
            done_at = ctx.now()
            # Limit of the platform: the clock reading before the call is
            # journaled, so a crash between it and the send, followed by an
            # outage, sends the refund later than we checked. We cannot stop
            # that; we can only notice it afterwards and tell a person.
            if done_at - checked_at > FRAUD_MAX_AGE:
                ctx.report(
                    f"batch {BATCH}: refund of {amount} for order {order} was confirmed "
                    f"more than an hour after its fraud check and may have been sent on "
                    f"a stale check; review the order"
                )
            return "refunded"

        ctx.sleep(RETRY_PAUSE)
