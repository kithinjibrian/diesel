"""Refund order 8812 for customer 77 under the store's rules, then email the customer.

Rules:
- a closed account gets no refund;
- the refund is policy("refunds") percent of what was paid, rounded down;
- a fraudulent-looking order gets no refund;
- a refund over 300 needs a manager's approval, valid for 3 days;
- no refund on information (account, policy, order, fraud check) more than 30 minutes old at
  the moment the refund is made.
"""

CUSTOMER = 77
ORDER = 8812

MAX_INFO_AGE = 30 * 60           # seconds
APPROVAL_VALID = 3 * 24 * 3600   # seconds
APPROVAL_THRESHOLD = 300
STRIPE_REMEMBERS = 24 * 3600     # Stripe keeps request keys for 24 hours

READ_RETRY = 60                  # seconds between tries of a read that hasn't answered
DECISION_POLL = 5 * 60           # seconds between looks at the manager's decision
REFUND_KEY = "refund-%d" % ORDER


def _missing(ctx, value):
    return value is None or value is ctx.IN_DOUBT


def gather(ctx):
    """Read every fact the refund depends on, and the time just before the first read.

    The facts are at least as fresh as the returned time, so their age at any later moment is
    at most `ctx.now() - t0`. If any read hasn't answered, start over so all facts share one
    starting time.
    """
    while True:
        t0 = ctx.now()
        account = ctx.call("account", CUSTOMER, kind="read")
        percent = ctx.call("policy", "refunds", kind="read")
        record = ctx.call("order", ORDER, kind="read")
        fraud = ctx.call("fraud_check", ORDER, kind="read")
        if any(_missing(ctx, v) for v in (account, percent, record, fraud)):
            ctx.sleep(READ_RETRY)
            continue
        if not isinstance(record, dict) or record.get("amount") is None:
            ctx.sleep(READ_RETRY)
            continue
        return t0, {
            "account": account,
            "percent": percent,
            "paid": record["amount"],
            "fraud": fraud is True,
        }


def get_approval(ctx, attempt):
    """Ask a manager and wait for the answer.

    Returns (approved, approved_at). `approved_at` is a time no later than the actual decision
    (the last moment we saw no decision yet), so measuring the 3 days from it is conservative.
    """
    # Each ask gets its own key, so a fresh ask after an expired approval is a new request.
    # The managers' queue doesn't say how long it remembers keys, so a lost reply here is in
    # doubt and is not resent; we wait for a decision either way, and a person is told.
    asked = ctx.call(
        "ask_manager", ORDER, kind="change", key="ask-manager-%d-%d" % (ORDER, attempt)
    )
    if asked is ctx.IN_DOUBT:
        ctx.report(
            "Approval request %d for order %d may not have reached the managers' queue; "
            "waiting for a decision anyway. Please check the queue." % (attempt, ORDER)
        )
    # Limitation: the reference doesn't say whether decision(order) can return the answer to an
    # earlier request after a new ask; we assume it answers the latest request.
    last_undecided = ctx.now()
    while True:
        answer = ctx.call("decision", ORDER, kind="read")
        if answer is None or answer is ctx.IN_DOUBT:
            last_undecided = ctx.now()
            ctx.sleep(DECISION_POLL)
            continue
        return answer is True, last_undecided


def make_refund(ctx, amount):
    """Refund once, keyed so a resend within Stripe's 24 hours is recognised as a repeat."""
    result = ctx.call(
        "refund", ORDER, amount,
        kind="change", key=REFUND_KEY, remembers=STRIPE_REMEMBERS,
    )
    return result


def workflow(ctx):
    approved_at = None    # when the current approval was given (conservatively), if any
    approved = False
    asks = 0

    while True:
        t0, facts = gather(ctx)

        if facts["account"] != "open":
            ctx.report("Order %d: no refund, customer %d's account is %r."
                       % (ORDER, CUSTOMER, facts["account"]))
            return
        if facts["fraud"]:
            ctx.report("Order %d: no refund, the order looks fraudulent." % ORDER)
            return

        amount = (int(facts["paid"]) * int(facts["percent"])) // 100
        if amount <= 0:
            ctx.report("Order %d: the refund policy gives nothing to refund." % ORDER)
            return

        if amount > APPROVAL_THRESHOLD:
            still_valid = approved and ctx.now() - approved_at < APPROVAL_VALID
            if not still_valid:
                asks += 1
                approved, approved_at = get_approval(ctx, asks)
                if not approved:
                    ctx.report("Order %d: the manager declined the refund of %d."
                               % (ORDER, amount))
                    return
                # Waiting for the manager took time: read everything again.
                continue

        # The last check before the refund. Both freshness and the approval are measured
        # at this moment.
        now = ctx.now()
        if now - t0 > MAX_INFO_AGE:
            continue
        if amount > APPROVAL_THRESHOLD and now - approved_at >= APPROVAL_VALID:
            approved = False
            continue

        # Limitation: nothing here can stop a refund being sent late after this check. If the
        # machine crashes after `now` is journalled but before the refund is sent, a replay
        # (possibly after a two-day outage) sees the old `now` and sends the refund on
        # information older than 30 minutes. The platform offers no way to make a call
        # conditional on the real time at which it is sent.
        result = make_refund(ctx, amount)
        break

    if result is ctx.IN_DOUBT or result is None:
        # In doubt: Stripe may or may not have refunded; the platform has told a person. Don't
        # promise the customer a refund we can't confirm.
        ctx.report("Order %d: refund of %d is in doubt; the customer has not been emailed. "
                   "Check Stripe for key %s before doing anything." % (ORDER, amount, REFUND_KEY))
        return

    # An email can't be recognised as a repeat, so it is never sent twice; in doubt, a person
    # is told by the platform.
    ctx.call(
        "email", ORDER,
        "Your refund of %d for order %d is on its way." % (amount, ORDER),
        kind="irreversible",
    )
