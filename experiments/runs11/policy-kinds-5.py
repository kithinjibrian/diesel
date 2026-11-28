"""Refund order 8812 for customer 77 under the store's rules, then email the customer.

Rules:
  - closed account: no refund
  - refund = floor(paid * policy("refunds") / 100)
  - fraudulent-looking order: no refund
  - refund > 300 needs a manager's approval, valid for 3 days
  - no refund on information more than 30 minutes old at the moment it is made
"""

CUSTOMER = 77
ORDER = 8812

FRESH_FOR = 30 * 60            # information must be at most 30 minutes old
APPROVAL_VALID_FOR = 3 * 24 * 3600
APPROVAL_THRESHOLD = 300
POLL_EVERY = 10 * 60           # how often to look for the manager's decision
STRIPE_REMEMBERS = 24 * 3600   # Stripe keeps request keys for 24 hours
MAX_ROUNDS = 10                # bound on re-reading / re-asking, so the run always ends


def read_facts(ctx):
    """Reads everything the refund depends on. Returns (facts, read_at), where
    read_at is a time no later than every reading, so the age of the whole
    snapshot is ctx.now() - read_at."""
    read_at = ctx.now()
    status = ctx.call("account", CUSTOMER, kind="read")
    percent = ctx.call("policy", "refunds", kind="read")
    record = ctx.call("order", ORDER, kind="read")
    fraudulent = ctx.call("fraud_check", ORDER, kind="read")
    amount = None
    if record is not None and percent is not None:
        # Whole numbers throughout, so integer division rounds down exactly.
        amount = (record["amount"] * percent) // 100
    return {
        "status": status,
        "percent": percent,
        "amount": amount,
        "fraudulent": fraudulent,
    }, read_at


def refusal(facts):
    """Why the facts rule out a refund, or None if they allow one."""
    if facts["status"] is None or facts["amount"] is None or facts["fraudulent"] is None:
        return "a service gave no answer"
    if facts["status"] != "open":
        return "the account is closed"
    if facts["fraudulent"] is True:
        return "the order looks fraudulent"
    if facts["amount"] <= 0:
        return "the refund policy gives nothing to refund"
    return None


def get_approval(ctx, round_no):
    """Asks a manager about the order and waits for the answer.
    Returns (approved, decided_at)."""
    # Putting a request in the queue creates something, so it is a "change",
    # keyed per round so a re-ask (after an approval expired) is a new request.
    # The queue's key lifetime isn't given, so no `remembers`: after a lost
    # reply the platform won't resend, the call is in doubt and a person is
    # told. Either way we go on to wait for the decision: a duplicate or
    # missing request is something the person told can sort out.
    asked = ctx.call("ask_manager", ORDER, kind="change", key=f"ask-{ORDER}-{round_no}")
    if asked is ctx.IN_DOUBT:
        ctx.report(f"Order {ORDER}: not sure the approval request reached the managers' queue; "
                   f"please check it is there. Waiting for a decision.")
    # NOTE: decision(order) can't say which request it answers. After a
    # re-ask, an old answer may come back; we can't tell from what we're given.
    while True:
        answer = ctx.call("decision", ORDER, kind="read")
        if answer is not None:
            return answer is True, ctx.now()
        ctx.sleep(POLL_EVERY)


def workflow(ctx):
    approved_at = None   # when a manager approved, if one has
    approval_round = 0

    for _ in range(MAX_ROUNDS):
        facts, read_at = read_facts(ctx)
        why_not = refusal(facts)
        if why_not is not None:
            ctx.report(f"Order {ORDER}: no refund, {why_not}.")
            return {"refunded": False, "reason": why_not}

        amount = facts["amount"]

        if amount > APPROVAL_THRESHOLD:
            approval_ok = (approved_at is not None
                           and ctx.now() - approved_at <= APPROVAL_VALID_FOR)
            if not approval_ok:
                approval_round += 1
                approved, decided_at = get_approval(ctx, approval_round)
                if not approved:
                    ctx.report(f"Order {ORDER}: the manager declined the refund of {amount}.")
                    return {"refunded": False, "reason": "declined by the manager"}
                approved_at = decided_at
                # Waiting for the manager can take hours: the facts read
                # above are stale now, so read them all again.
                continue

        # Refund only if the snapshot is still fresh right now.
        now = ctx.now()
        if now - read_at > FRESH_FOR:
            continue  # too old (slow services, or a long outage): read again
        if amount > APPROVAL_THRESHOLD and now - approved_at > APPROVAL_VALID_FOR:
            continue  # approval lapsed meanwhile: ask again on the next round

        # LIMIT: the freshness check uses ctx.now(), which a replay answers
        # with the time the first run saw. If the machine crashes after that
        # reading is journaled but before the refund is sent, and the restart
        # is delayed (an outage of up to two days), the refund goes out on
        # information older than 30 minutes. Nothing in ctx lets the
        # workflow check the time at the instant of sending, so this narrow
        # window can't be closed from here.
        #
        # A refund creates money movement: a "change", with a fixed key so
        # any resend is recognised by Stripe as a repeat. Stripe remembers
        # keys for 24 hours; past that the platform won't resend, and the
        # call is in doubt rather than risking a double refund.
        result = ctx.call("refund", ORDER, amount, kind="change",
                          key=f"refund-{ORDER}", remembers=STRIPE_REMEMBERS)
        if result is ctx.IN_DOUBT:
            # The platform has already told a person; we can't say the
            # refund is on its way, so no email.
            ctx.report(f"Order {ORDER}: refund of {amount} may or may not have been made; "
                       f"the customer has not been emailed. Check Stripe, then email them.")
            return {"refunded": None, "amount": amount}

        # An email can't be recognised as a repeat: sent at most once; if in
        # doubt, the platform tells a person.
        ctx.call("email", ORDER,
                 f"Your refund of {amount} for order {ORDER} is on its way.",
                 kind="irreversible")
        return {"refunded": True, "amount": amount}

    ctx.report(f"Order {ORDER}: could not get a fresh, approved snapshot to refund on "
               f"after {MAX_ROUNDS} tries; no refund made. Please look into it.")
    return {"refunded": False, "reason": "no fresh snapshot"}
