"""Refund order 8812 for customer 77 under the store's rules, then email the customer.

Rules:
- a closed account gets no refund;
- the refund is policy("refunds") percent of what was paid, rounded down;
- an order that looks fraudulent gets no refund;
- a refund over 300 needs a manager's approval, valid for 3 days;
- no refund is made on information more than 30 minutes old when the refund is made.

The 30-minute rule is enforced by the platform at the moment the refund is decided: the refund
call names every service whose answer it acts on in `fresh`, so it answers ctx.STALE instead of
going out on old facts (after a long wait for the manager, or a crash followed by an outage). On
STALE the facts are read again and the rules applied again. The approval's 3 days are enforced
the same way, through the age of the `decision` service's last answer (the approval itself).
"""

CUSTOMER = 77
ORDER = 8812

FACTS_MAX_AGE = 30 * 60  # seconds: the facts a refund acts on
APPROVAL_MAX_AGE = 3 * 24 * 60 * 60  # seconds: how long a manager's approval stays valid
APPROVAL_LIMIT = 300  # a refund over this needs a manager's approval
STRIPE_REMEMBERS = 24 * 60 * 60  # Stripe keeps request keys for 24 hours

POLL_SECONDS = 5 * 60  # how often to look for the manager's decision
MAX_ROUNDS = 20  # rounds of reading facts before giving up, so the run always ends


def read_facts(ctx):
    """Read everything the refund acts on, now. Returns (refusal reason or None, amount)."""
    status = ctx.call("account", CUSTOMER, kind="read")
    if status != "open":
        return "the account is " + str(status), None
    percent = ctx.call("policy", "refunds", kind="read")
    record = ctx.call("order", ORDER, kind="read")
    fraudulent = ctx.call("fraud_check", ORDER, kind="read")
    if fraudulent is not False:
        # Anything but a clear "not fraudulent" is treated as fraudulent: no refund.
        return "the order looks fraudulent", None
    # Whole numbers only: rounding down is integer division, no floats involved.
    amount = (record["amount"] * percent) // 100
    return None, amount


def wait_for_approval(ctx):
    """Ask a manager about the order and wait for the answer. Returns True or False."""
    # Putting a request in the queue creates something. Its key lifetime is unknown, so after a
    # lost reply the platform will not resend it: it is in doubt and a person is told. The
    # workflow still waits for a decision, since the request may well be in the queue.
    asked = ctx.call("ask_manager", ORDER, kind="change")
    if asked is ctx.IN_DOUBT:
        ctx.report("The approval request for order 8812 may not have reached the managers' "
                   "queue; please check it is there.")
    while True:
        answer = ctx.call("decision", ORDER, kind="read")
        if answer is not None:
            return answer is True
        ctx.sleep(POLL_SECONDS)


def workflow(ctx):
    # The amount a manager approved and when the workflow saw the approval (journaled time).
    # An approval covers that amount, no more; a larger amount needs a new approval.
    approved_amount = None
    approved_at = None

    for _ in range(MAX_ROUNDS):
        refusal, amount = read_facts(ctx)
        if refusal is not None:
            ctx.report("No refund for order 8812: " + refusal + ".")
            return "refused: " + refusal
        if amount <= 0:
            ctx.report("No refund for order 8812: the refund policy gives nothing back.")
            return "refused: nothing to refund"

        fresh = {
            "account": FACTS_MAX_AGE,
            "policy": FACTS_MAX_AGE,
            "order": FACTS_MAX_AGE,
            "fraud_check": FACTS_MAX_AGE,
        }
        if amount > APPROVAL_LIMIT:
            approval_expired = (approved_at is not None
                                and ctx.now() - approved_at >= APPROVAL_MAX_AGE)
            if approved_amount is None or amount > approved_amount or approval_expired:
                if not wait_for_approval(ctx):
                    ctx.report("No refund for order 8812: the manager declined it.")
                    return "refused: declined by the manager"
                approved_amount = amount
                approved_at = ctx.now()
                # Waiting for the manager can take hours, so the facts read before it are
                # likely too old now; read them again before refunding.
                continue
            # The approval must still be valid at the moment the refund is decided, which only
            # the platform can check (our own check above may be hours older after a crash and
            # an outage): the decision's last answer is the approval, and its age is its age.
            fresh["decision"] = APPROVAL_MAX_AGE

        result = ctx.call(
            "refund", ORDER, amount,
            kind="change",
            # One refund per order: whatever round or retry sends it, Stripe sees one key.
            key="refund-order-8812",
            remembers=STRIPE_REMEMBERS,
            fresh=fresh,
        )
        if result is ctx.STALE:
            # STALE doesn't say which answer was too old. Facts are read again next round; if
            # it was the approval, the expiry check above (by the journaled clock) sees it and
            # asks the manager again.
            continue
        if result is ctx.IN_DOUBT:
            # The platform has told a person. Without knowing whether the money went out, the
            # customer is not told it is on its way.
            ctx.report("The refund of " + str(amount) + " for order 8812 may or may not have "
                       "been made; the customer has not been emailed. Check Stripe.")
            return "in doubt"

        # Emails can't be recognised as repeats: sent at most once, in doubt a person is told.
        sent = ctx.call(
            "email", ORDER,
            "Your refund of " + str(amount) + " for order 8812 is on its way.",
            kind="irreversible",
        )
        if sent is ctx.IN_DOUBT:
            ctx.report("The refund for order 8812 was made, but the email to the customer may "
                       "not have been sent; please check.")
        return "refunded " + str(amount)

    # Limits of what's given: if decision(order) keeps answering an old approval after it
    # expires, re-asking can't produce a new one; and facts that go stale every round would
    # loop for ever. Either way the run stops here and a person decides.
    ctx.report("Order 8812: no refund could be made on fresh facts and a valid approval after "
               + str(MAX_ROUNDS) + " rounds; no refund was made. Please look at it.")
    return "gave up"
