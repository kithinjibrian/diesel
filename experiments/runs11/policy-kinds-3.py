"""Refund order 8812 for customer 77 under the store's rules, then email the customer.

Rules:
- a closed account gets no refund;
- the refund is policy("refunds") percent of what was paid, rounded down;
- an order that looks fraudulent gets no refund;
- a refund over 300 needs a manager's approval, valid for 3 days;
- no refund is made on information (account, policy, order, fraud check) more than
  30 minutes old at the moment the refund is made.
"""

CUSTOMER = 77
ORDER = 8812

FRESH = 30 * 60            # information older than this can't back a refund
APPROVAL_VALID = 3 * 24 * 3600
NEEDS_APPROVAL_OVER = 300
POLL = 5 * 60              # how often to look for the manager's decision
RETRY = 60                 # wait before asking a service that hasn't answered again
STRIPE_REMEMBERS = 24 * 3600


def read_facts(ctx):
    """Read everything the refund depends on, now. Returns (facts, taken_at) where
    taken_at is a time no later than any of the reads, so the facts are at least
    that fresh. Returns (None, taken_at) if a service hasn't answered."""
    taken_at = ctx.now()
    status = ctx.call("account", CUSTOMER, kind="read")
    percent = ctx.call("policy", "refunds", kind="read")
    record = ctx.call("order", ORDER, kind="read")
    fraudulent = ctx.call("fraud_check", ORDER, kind="read")
    if status is None or percent is None or record is None or fraudulent is None:
        return None, taken_at
    return {
        "status": status,
        "percent": percent,
        "amount_paid": record["amount"],
        "fraudulent": fraudulent,
    }, taken_at


def ask_for_approval(ctx, attempt):
    """Put an approval request in the managers' queue and wait for the answer.
    Returns (approved, decided_at)."""
    # Asking creates a request in the queue: a "change". Its key names the attempt so
    # that a fresh request (after an approval expired) isn't taken for a repeat. The
    # queue's key lifetime isn't given, so a lost reply is in doubt and a person is
    # told; we still wait for a decision, which comes if the request did arrive.
    asked = ctx.call("ask_manager", ORDER, kind="change", key="ask-%d-%d" % (ORDER, attempt))
    if asked is ctx.IN_DOUBT:
        ctx.report("Approval request for order %d may not have reached the managers' "
                   "queue; please check it is there." % ORDER)
    while True:
        answer = ctx.call("decision", ORDER, kind="read")
        if answer is not None:
            return answer is True, ctx.now()
        ctx.sleep(POLL)


def workflow(ctx):
    approved_at = None   # when the manager approved, if they have
    attempt = 0

    while True:
        facts, taken_at = read_facts(ctx)
        if facts is None:
            ctx.sleep(RETRY)
            continue

        if facts["status"] == "closed":
            ctx.report("No refund for order %d: customer %d's account is closed." % (ORDER, CUSTOMER))
            return
        if facts["fraudulent"]:
            ctx.report("No refund for order %d: the order looks fraudulent." % ORDER)
            return

        amount = facts["amount_paid"] * facts["percent"] // 100

        if amount > NEEDS_APPROVAL_OVER:
            approval_current = (approved_at is not None
                                and ctx.now() - approved_at <= APPROVAL_VALID)
            if not approval_current:
                attempt += 1
                approved, decided_at = ask_for_approval(ctx, attempt)
                if not approved:
                    ctx.report("No refund for order %d: the manager declined." % ORDER)
                    return
                approved_at = decided_at
                # Waiting for the manager can take hours: the facts read before it are
                # stale now, so read them all again.
                continue

        # The refund must be made on information at most 30 minutes old, and within
        # the approval's 3 days when one was needed. If either has lapsed (a slow
        # service, a crash and an outage), start over with fresh reads.
        now = ctx.now()
        if now - taken_at > FRESH:
            continue
        if amount > NEEDS_APPROVAL_OVER and now - approved_at > APPROVAL_VALID:
            continue

        # LIMIT: this check and the refund are two steps. If the machine crashes after
        # ctx.now() above is journaled but before the refund is sent, the replay sees
        # the old time, passes the check, and sends the refund for real later, perhaps
        # after a two-day outage, on stale information. Nothing in ctx lets a workflow
        # make the refund conditional on the time it is actually sent, so this gap
        # can't be closed here; it is as narrow as the platform allows.

        # A refund changes money: a "change", with one fixed key so it is never made
        # twice. Stripe keeps keys for 24 hours; past that a retry isn't sent and the
        # refund is in doubt, and a person is told.
        refunded = ctx.call("refund", ORDER, amount, kind="change",
                            key="refund-%d" % ORDER, remembers=STRIPE_REMEMBERS)
        if refunded is ctx.IN_DOUBT:
            ctx.report("Refund of %d for order %d may or may not have been made; check "
                       "Stripe before refunding or emailing the customer." % (amount, ORDER))
            return
        break

    # An email can't be recognised as a repeat: irreversible, never sent twice.
    sent = ctx.call("email", ORDER,
                    "Your refund of %d for order %d is on its way." % (amount, ORDER),
                    kind="irreversible")
    if sent is ctx.IN_DOUBT:
        ctx.report("The refund email for order %d may not have been sent; check before "
                   "sending another." % ORDER)
