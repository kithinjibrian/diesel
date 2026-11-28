"""Refund order 8812 for customer 77 under the store's rules, then email the customer.

Rules:
- a closed account gets no refund;
- the refund is policy("refunds") percent of what was paid, rounded down;
- an order that looks fraudulent gets no refund;
- a refund over 300 needs a manager's approval, valid for 3 days;
- no refund is made on information (account, policy, order, fraud check) more than
  30 minutes old at the moment the refund is made. The platform enforces this through
  `fresh`: a refund that would act on older facts answers ctx.STALE without being sent,
  and the workflow reads everything again and decides again.
"""

CUSTOMER = 77
ORDER = 8812

FRESH_SECONDS = 30 * 60
APPROVAL_VALID_SECONDS = 3 * 24 * 60 * 60
APPROVAL_THRESHOLD = 300

# Stripe remembers request keys for 24 hours.
STRIPE_REMEMBERS = 24 * 60 * 60

POLL_SECONDS = 60  # between reads of a service that hasn't answered yet
DECISION_POLL_SECONDS = 10 * 60  # between asks for the manager's decision

# Every fact a refund acts on must be at most 30 minutes old when the refund is decided.
REFUND_FRESH = {
    "account": FRESH_SECONDS,
    "policy": FRESH_SECONDS,
    "order": FRESH_SECONDS,
    "fraud_check": FRESH_SECONDS,
}


def _read(ctx, name, *args):
    """A read, asked again until the service answers (None means no answer yet)."""
    while True:
        answer = ctx.call(name, *args, kind="read")
        if answer is not None:
            return answer
        ctx.sleep(POLL_SECONDS)


def _refund_amount(paid, percent):
    """`percent` of `paid`, rounded down to a whole number."""
    if isinstance(paid, int) and isinstance(percent, int):
        return paid * percent // 100
    # A non-integer percentage: floor by hand (no imports needed, works for negatives too).
    exact = paid * percent / 100
    whole = int(exact)
    return whole - 1 if whole > exact else whole


def _get_approval(ctx, attempt):
    """Ask a manager about the order and wait for the answer.

    Returns (approved, earliest_decision_time). The decision's time isn't given by the
    service, so the approval is taken as made as early as it could have been: at the last
    moment the decision service was seen without an answer. That way an approval is never
    trusted for longer than 3 days, even if the workflow was down when it was given.
    """
    # Each request gets its own key, so a fresh request after an expired approval is a
    # new request and not a repeat of the old one. The queue's key lifetime isn't known,
    # so the platform won't resend after a lost reply; the call may then be in doubt.
    asked = ctx.call("ask_manager", ORDER, kind="change", key=f"ask-{ORDER}-{attempt}")
    if asked is ctx.IN_DOUBT:
        # The request may or may not be in the queue. A second request is harmless (the
        # manager sees the order twice); a missing one would leave us waiting forever.
        ctx.report(
            f"Approval request for order {ORDER} may not have reached the managers' "
            f"queue; sending it again."
        )
        ctx.call("ask_manager", ORDER, kind="change", key=f"ask-{ORDER}-{attempt}-again")

    # LIMIT: decision(order) carries no request id or timestamp, so if an earlier decision
    # for this order exists, it can't be told apart from an answer to this request. We
    # treat whatever it answers as the answer, dated by our own polling (see above).
    last_unanswered = ctx.now()
    while True:
        decided = ctx.call("decision", ORDER, kind="read")
        if decided is not None:
            return bool(decided), last_unanswered
        last_unanswered = ctx.now()
        ctx.sleep(DECISION_POLL_SECONDS)


def workflow(ctx):
    approval_at = None  # earliest time the current approval could have been given
    approved_amount = None  # the amount the manager saw when approving
    approval_attempts = 0

    while True:
        # Read every fact anew, so the refund acts on what is true now.
        status = _read(ctx, "account", CUSTOMER)
        if status == "closed":
            return "no refund: the account is closed"

        percent = _read(ctx, "policy", "refunds")
        record = _read(ctx, "order", ORDER)
        paid = record["amount"]

        fraudulent = _read(ctx, "fraud_check", ORDER)
        if fraudulent:
            return "no refund: the order looks fraudulent"

        amount = _refund_amount(paid, percent)
        if amount <= 0:
            return "no refund: the policy refunds nothing"

        if amount > APPROVAL_THRESHOLD:
            approval_valid = (
                approval_at is not None
                and amount <= approved_amount
                and ctx.now() - approval_at <= APPROVAL_VALID_SECONDS
            )
            if not approval_valid:
                approval_attempts += 1
                approved, approval_at = _get_approval(ctx, approval_attempts)
                if not approved:
                    return "no refund: the manager declined"
                approved_amount = amount
                # Waiting for the manager can take hours: read the facts again before
                # refunding, rather than acting on what was read before asking.
                continue

            # The approval must still hold when the refund is sent; the gap between this
            # check and the send is a single step, far less than the 3 days' margin.

        result = ctx.call(
            "refund",
            ORDER,
            amount,
            kind="change",
            key=f"refund-{ORDER}",
            remembers=STRIPE_REMEMBERS,
            fresh=REFUND_FRESH,
        )
        if result is ctx.STALE:
            # Some fact is over 30 minutes old: nothing was sent. Read again and decide again.
            continue
        if result is ctx.IN_DOUBT:
            # The refund may or may not have been made (e.g. a lost reply followed by an
            # outage longer than Stripe remembers keys). Sending it again could refund
            # twice, so a person must check Stripe; don't tell the customer anything yet.
            ctx.report(
                f"Refund of {amount} for order {ORDER} is in doubt: check Stripe before "
                f"refunding or emailing the customer."
            )
            return "refund in doubt: a person has been told"
        break

    sent = ctx.call(
        "email",
        ORDER,
        f"Your refund of {amount} for order {ORDER} is on its way.",
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        # The platform has already told a person; an email is never sent twice.
        return "refunded; the email to the customer is in doubt"
    return "refunded and emailed"
