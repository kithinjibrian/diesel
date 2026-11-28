"""Refund order 8812 for customer 77 under the store's rules, then email the customer.

Rules:
- closed account: no refund
- refund = floor(paid * policy% / 100)
- fraudulent order: no refund
- refund > 300 needs a manager's approval, valid for 3 days
- never refund on information more than 30 minutes old at the moment of the refund
"""

import math

CUSTOMER = 77
ORDER = 8812

FRESH = 30 * 60              # information is good for 30 minutes
APPROVAL_VALID = 3 * 24 * 3600
APPROVAL_LIMIT = 300
POLL = 5 * 60                # how often to look for the manager's decision
STRIPE_REMEMBERS = 24 * 3600


def read(ctx, name, *args):
    """A read that waits until the service answers."""
    while True:
        answer = ctx.call(name, *args, kind="read")
        if answer is not None:
            return answer
        ctx.sleep(60)


def gather(ctx):
    """Read everything the refund depends on. Returns (time read, facts).

    The time is taken *before* the reads, so it is never later than when
    any of the facts was read: an age measured from it is never an
    underestimate."""
    read_at = ctx.now()
    status = read(ctx, "account", CUSTOMER)
    percent = read(ctx, "policy", "refunds")
    record = read(ctx, "order", ORDER)
    fraudulent = read(ctx, "fraud_check", ORDER)
    amount = math.floor(record["amount"] * percent / 100)
    return read_at, {
        "open": status == "open",
        "fraudulent": fraudulent is True,
        "amount": amount,
    }


def get_approval(ctx, amount):
    """Ask a manager and wait for the answer.

    Returns (approved, asked_at). The approval is counted from the moment
    we asked: the manager decided after that, so counting from the ask can
    only make the 3 days end early, never late."""
    asked_at = ctx.now()
    # Putting a request in the queue creates something, so it is a change.
    # The queue's key lifetime isn't given, so a lost reply can't be retried:
    # it answers IN_DOUBT and a person is told. Either way we wait for a
    # decision; if the request never reached the queue, the person told can
    # file it.
    asked = ctx.call("ask_manager", ORDER, kind="change")
    if asked is ctx.IN_DOUBT:
        ctx.report(
            f"Order {ORDER}: unsure whether the approval request for a refund "
            f"of {amount} reached the managers' queue; waiting for a decision."
        )
    while True:
        decided = ctx.call("decision", ORDER, kind="read")
        if decided is not None:
            return decided is True, asked_at
        ctx.sleep(POLL)


def workflow(ctx):
    approval = None   # (asked_at, amount approved) once a manager has approved

    while True:
        read_at, facts = gather(ctx)

        if not facts["open"]:
            ctx.report(f"Order {ORDER}: customer {CUSTOMER}'s account is closed; no refund.")
            return "closed"
        if facts["fraudulent"]:
            ctx.report(f"Order {ORDER} looks fraudulent; no refund.")
            return "fraud"

        amount = facts["amount"]
        if amount <= 0:
            ctx.report(f"Order {ORDER}: the refund comes to {amount}; nothing to refund.")
            return "nothing"

        if amount > APPROVAL_LIMIT:
            valid = (
                approval is not None
                and amount <= approval[1]
                and ctx.now() - approval[0] < APPROVAL_VALID
            )
            if not valid:
                approved, asked_at = get_approval(ctx, amount)
                if not approved:
                    ctx.report(f"Order {ORDER}: the manager declined a refund of {amount}.")
                    return "declined"
                approval = (asked_at, amount)
                # Waiting may have taken hours: read everything again.
                continue

        # The last check before the refund. If the facts have aged past 30
        # minutes (or the approval has run out), start again from fresh reads.
        now = ctx.now()
        if now - read_at > FRESH:
            continue
        if amount > APPROVAL_LIMIT and now - approval[0] >= APPROVAL_VALID:
            continue

        # LIMIT: a crash between the clock reading above and the refund being
        # sent, followed by an outage, means the replay sees the old clock
        # reading and sends the refund days later, on stale facts. Nothing in
        # this platform lets the program check the clock *as* the call is sent,
        # so this window (a few instructions wide) can't be closed here.
        # Retries are safe: Stripe remembers keys for 24 hours, and past that
        # the platform won't resend, so the refund is never made twice.
        refunded = ctx.call(
            "refund", ORDER, amount,
            kind="change",
            key=f"refund-{ORDER}",
            remembers=STRIPE_REMEMBERS,
        )
        if refunded is ctx.IN_DOUBT:
            # A person has been told; don't promise the customer a refund
            # that may not exist.
            ctx.report(
                f"Order {ORDER}: refund of {amount} is in doubt; the customer "
                f"has not been emailed. Check Stripe, then email if it went through."
            )
            return "in doubt"
        break

    # An email can't be recognised as a repeat: never sent twice; if its fate
    # is unknown, a person is told by the platform.
    sent = ctx.call(
        "email", ORDER,
        f"Your refund of {amount} for order {ORDER} is on its way.",
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        ctx.report(f"Order {ORDER}: refund made, but unsure whether the customer was emailed.")
    return "refunded"
