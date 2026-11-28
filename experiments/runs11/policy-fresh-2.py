"""Refund order 8812 for customer 77 under the store's rules, then email the customer.

Rules:
- closed account: no refund;
- refund = floor(paid * policy% / 100);
- fraudulent-looking order: no refund;
- refund over 300: needs a manager's approval, valid for 3 days;
- every fact the refund rests on (account, policy, order, fraud check) must be at most
  30 minutes old when the refund is made. The platform enforces this with `fresh`: if any
  of them is too old the refund isn't sent and answers ctx.STALE, and we read them again.
"""

CUSTOMER = 77
ORDER = 8812

MINUTE = 60
HOUR = 60 * MINUTE
DAY = 24 * HOUR

FACTS_MAX_AGE = 30 * MINUTE
APPROVAL_VALID = 3 * DAY
APPROVAL_THRESHOLD = 300
POLL_EVERY = 5 * MINUTE

# Stripe remembers request keys for 24 hours.
STRIPE_REMEMBERS = DAY

FACTS_FRESH = {
    "account": FACTS_MAX_AGE,
    "policy": FACTS_MAX_AGE,
    "order": FACTS_MAX_AGE,
    "fraud_check": FACTS_MAX_AGE,
}


def read_facts(ctx):
    """Reads everything the refund decision rests on, now."""
    status = ctx.call("account", CUSTOMER, kind="read")
    percent = ctx.call("policy", "refunds", kind="read")
    record = ctx.call("order", ORDER, kind="read")
    fraudulent = ctx.call("fraud_check", ORDER, kind="read")
    return status, percent, record, fraudulent


def decide(status, percent, record, fraudulent):
    """Returns (amount, None) when a refund is allowed, or (None, reason) when it isn't."""
    if status is None or percent is None or record is None or fraudulent is None:
        return None, "a service did not answer"
    if status != "open":
        return None, "account is closed"
    if fraudulent:
        return None, "order looks fraudulent"
    # Whole-number arithmetic rounds down without floating point.
    amount = (record["amount"] * percent) // 100
    if amount <= 0:
        return None, "nothing to refund under the current policy"
    return amount, None


def ask_and_wait_for_manager(ctx, attempt):
    """Asks a manager to approve the order's refund and waits for the answer.

    Returns True (approved) or False (declined). `attempt` keys each request, so a new
    request is made only when an earlier approval has expired.
    """
    # Putting a request in the queue creates something: a "change". The queue's key
    # lifetime isn't given, so a lost reply leaves it in doubt; a person is told by the
    # platform, and we still wait for a decision (the request may well be there).
    asked = ctx.call("ask_manager", ORDER, kind="change", key=f"ask-{ORDER}-{attempt}")
    if asked is ctx.IN_DOUBT:
        ctx.report(f"Order {ORDER}: unsure whether the approval request reached the "
                   f"managers' queue; waiting for a decision anyway. Please check the queue.")
    waited = 0
    reminded = False
    while True:
        answer = ctx.call("decision", ORDER, kind="read")
        if answer is not None:
            return bool(answer)
        ctx.sleep(POLL_EVERY)
        waited += POLL_EVERY
        if not reminded and waited >= DAY:
            ctx.report(f"Order {ORDER}: still waiting for a manager's decision after a day.")
            reminded = True


def workflow(ctx):
    approved_at = None   # when the current approval was given, if any
    approved_for = None  # the amount the manager was shown (the amount at asking time)
    asks = 0

    while True:
        status, percent, record, fraudulent = read_facts(ctx)
        amount, reason = decide(status, percent, record, fraudulent)
        if amount is None:
            ctx.report(f"Order {ORDER}: no refund ({reason}).")
            return {"refunded": False, "reason": reason}

        fresh = dict(FACTS_FRESH)
        if amount > APPROVAL_THRESHOLD:
            # An approval counts while it is under 3 days old. If the amount has grown
            # beyond what the manager approved, ask again: an approval for less doesn't
            # cover more. (The task doesn't say whether an approval is tied to an amount;
            # this is the cautious reading.)
            valid = (approved_at is not None
                     and ctx.now() - approved_at <= APPROVAL_VALID
                     and amount <= approved_for)
            if not valid:
                asks += 1
                approved = ask_and_wait_for_manager(ctx, asks)
                if not approved:
                    ctx.report(f"Order {ORDER}: the manager declined the refund of {amount}.")
                    return {"refunded": False, "reason": "manager declined"}
                approved_at = ctx.now()
                approved_for = amount
                # The wait may have taken hours: the facts are re-read before refunding.
                continue
            # The platform also checks the approval's age at the moment the refund is
            # decided: the last answer of `decision` is the approval itself.
            fresh["decision"] = APPROVAL_VALID

        result = ctx.call(
            "refund", ORDER, amount,
            kind="change",
            key=f"refund-{ORDER}",
            remembers=STRIPE_REMEMBERS,
            fresh=fresh,
        )
        if result is ctx.STALE:
            # Something the refund rests on (or the approval) is too old, e.g. after a
            # crash and an outage. Nothing was sent: read everything again and decide anew.
            continue
        if result is ctx.IN_DOUBT:
            # The platform has told a person. Don't tell the customer a refund is on its
            # way when we don't know that it is.
            ctx.report(f"Order {ORDER}: refund of {amount} is in doubt; check Stripe "
                       f"before telling the customer anything.")
            return {"refunded": None, "amount": amount}
        break

    # An email can't be recognised as a repeat: never sent twice; in doubt, a person is told.
    sent = ctx.call(
        "email", ORDER,
        f"Your refund of {amount} for order {ORDER} is on its way.",
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        ctx.report(f"Order {ORDER}: unsure whether the refund email reached the customer.")
    return {"refunded": True, "amount": amount}
