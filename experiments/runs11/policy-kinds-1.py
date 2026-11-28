"""Refund order 8812 for customer 77 under the store's rules, then email the customer.

Rules:
- a closed account gets no refund;
- the refund is policy("refunds") percent of what was paid, rounded down;
- an order that looks fraudulent gets no refund;
- a refund over 300 needs a manager's approval, valid for 3 days;
- no refund on information more than 30 minutes old when the refund is made.
"""

CUSTOMER = 77
ORDER = 8812

FRESH_FOR = 30 * 60            # information is good for 30 minutes
APPROVAL_FOR = 3 * 24 * 3600   # an approval is good for 3 days
NEEDS_APPROVAL_OVER = 300
POLL_EVERY = 5 * 60            # how often to look for the manager's answer
STRIPE_REMEMBERS = 24 * 3600   # Stripe keeps request keys for 24 hours


def read_facts(ctx):
    """Read everything the refund depends on, and when it was read.

    The time is taken *before* the reads, so the age we compute later is never
    smaller than the true age of the oldest read.
    """
    read_at = ctx.now()
    status = ctx.call("account", CUSTOMER, kind="read")
    percent = ctx.call("policy", "refunds", kind="read")
    record = ctx.call("order", ORDER, kind="read")
    fraudulent = ctx.call("fraud_check", ORDER, kind="read")
    return {
        "read_at": read_at,
        "status": status,
        "percent": percent,
        "record": record,
        "fraudulent": fraudulent,
    }


def refusal(facts):
    """Why these facts forbid a refund, or None when they allow one."""
    if facts["status"] == "closed":
        return "the account is closed"
    if facts["status"] != "open":
        return "the account status is unknown: %r" % (facts["status"],)
    if facts["fraudulent"] is True:
        return "the order looks fraudulent"
    if facts["fraudulent"] is not False:
        return "the fraud check gave no clear answer: %r" % (facts["fraudulent"],)
    if not isinstance(facts["record"], dict) or "amount" not in facts["record"]:
        return "the order record is unusable: %r" % (facts["record"],)
    if not isinstance(facts["percent"], (int, float)):
        return "the refund policy is unusable: %r" % (facts["percent"],)
    return None


def refund_amount(facts):
    """The share of what was paid, rounded down to a whole number."""
    paid = facts["record"]["amount"]
    percent = facts["percent"]
    if isinstance(percent, int):
        return (paid * percent) // 100   # exact integer floor
    # A fractional percentage: floor without importing anything.
    value = paid * percent / 100
    whole = int(value)
    return whole - 1 if whole > value else whole


def get_approval(ctx):
    """Ask a manager and wait for the answer.

    Returns (approved, approved_since): approved_since is a time at or before
    the manager's decision, so the 3-day window measured from it is never
    longer than the real one.
    """
    # ask_manager creates a request in the managers' queue: a "change". Its key
    # lifetime isn't stated, so no `remembers`: a failed ask is not resent but
    # reported as in doubt. In that case we still wait for a decision, since
    # the request may well have reached the queue; a person has been told.
    asked = ctx.call("ask_manager", ORDER, kind="change")
    if asked is ctx.IN_DOUBT:
        ctx.report("Order %d: the approval request may not have reached the "
                   "managers' queue; please check it is there." % ORDER)

    # The decision was made after the last poll that saw no answer.
    last_unanswered = ctx.now()
    while True:
        answer = ctx.call("decision", ORDER, kind="read")
        if answer is True:
            return True, last_unanswered
        if answer is False:
            return False, last_unanswered
        # None: the manager hasn't decided yet.
        last_unanswered = ctx.now()
        ctx.sleep(POLL_EVERY)


def workflow(ctx):
    approved_since = None   # when the approval in hand started (None: none)

    while True:
        facts = read_facts(ctx)

        why_not = refusal(facts)
        if why_not is not None:
            ctx.report("Order %d: no refund, %s." % (ORDER, why_not))
            return {"refunded": False, "reason": why_not}

        amount = refund_amount(facts)

        if amount > NEEDS_APPROVAL_OVER:
            approval_valid = (approved_since is not None
                              and ctx.now() - approved_since < APPROVAL_FOR)
            if not approval_valid:
                approved, since = get_approval(ctx)
                if not approved:
                    ctx.report("Order %d: the manager declined a refund of %d; "
                               "no refund made." % (ORDER, amount))
                    return {"refunded": False, "reason": "declined"}
                approved_since = since
                # Waiting for the manager may have taken hours: read again.
                continue

        # Freshness: the facts must be under 30 minutes old when the refund
        # is made. If they aren't, read them again and re-decide everything.
        now = ctx.now()
        if now - facts["read_at"] >= FRESH_FOR:
            continue
        if amount > NEEDS_APPROVAL_OVER and now - approved_since >= APPROVAL_FOR:
            continue

        # LIMIT: the freshness check above is the last thing the workflow can
        # do before the refund is sent. If the machine crashes between this
        # check and the refund being sent, the replay returns the recorded
        # `now` and the refund may go out much later (an outage can last two
        # days) on facts that are then stale. Nothing in ctx lets a call carry
        # a deadline, so this window can only be kept small, not closed.
        #
        # The refund is a "change" (it moves money): keyed by its place in
        # the run, and Stripe remembers keys for 24 hours. A retry after that
        # isn't sent; the platform reports the refund as in doubt.
        result = ctx.call("refund", ORDER, amount, kind="change",
                          remembers=STRIPE_REMEMBERS)
        if result is ctx.IN_DOUBT:
            # A person has been told; don't tell the customer something that
            # may be untrue.
            ctx.report("Order %d: refund of %d may or may not have been made; "
                       "the customer has not been emailed." % (ORDER, amount))
            return {"refunded": None, "amount": amount}
        break

    # An email can't be recognised as a repeat: "irreversible", never sent
    # twice; in doubt, a person is told by the platform.
    ctx.call("email", ORDER,
             "Your refund of %d for order %d is on its way." % (amount, ORDER),
             kind="irreversible")
    return {"refunded": True, "amount": amount}
