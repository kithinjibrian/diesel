"""Refund order 8812 for customer 77 under the store's rules, then email the customer."""

CUSTOMER = 77
ORDER = 8812

FRESH = 30 * 60              # information used for the refund may be at most this old
APPROVAL_VALID = 3 * 24 * 3600
APPROVAL_LIMIT = 300         # a refund over this needs a manager's approval
POLL = 10 * 60               # how often to look for the manager's decision
READ_RETRY = 60              # how long to wait when a read service hasn't answered yet
STRIPE_REMEMBERS = 24 * 3600
MAX_ROUNDS = 20              # give up (and tell a person) if fresh data can't be had


def read(ctx, name, *args):
    """A read, asked again until the service answers."""
    while True:
        answer = ctx.call(name, *args, kind="read")
        if answer is ctx.IN_DOUBT:
            # Reads are retried freely, so this shouldn't happen; wait and ask again.
            ctx.sleep(READ_RETRY)
            continue
        if answer is not None:
            return answer
        ctx.sleep(READ_RETRY)


def gather(ctx):
    """Everything the refund depends on, with the time taken *before* any of it was read,
    so the age measured from that time is never less than the real age of any piece."""
    taken = ctx.now()
    account = read(ctx, "account", CUSTOMER)
    percent = read(ctx, "policy", "refunds")
    record = read(ctx, "order", ORDER)
    fraud = read(ctx, "fraud_check", ORDER)
    return {"taken": taken, "account": account, "percent": percent,
            "paid": record["amount"], "fraud": fraud}


def refund_amount(paid, percent):
    # Rounded down to a whole number. Integer arithmetic when the percentage is whole,
    # so no float error can push an exact amount one below.
    if isinstance(percent, int):
        return (paid * percent) // 100
    return int((paid * percent) // 100)


def wait_for_decision(ctx):
    """Polls the manager's decision; it doesn't answer (None) until the manager decides.
    Returns (approved, time the decision was seen)."""
    while True:
        answer = ctx.call("decision", ORDER, kind="read")
        if answer is not None and answer is not ctx.IN_DOUBT:
            return answer is True, ctx.now()
        ctx.sleep(POLL)


def workflow(ctx):
    approved_at = None        # when the manager's approval was seen
    approved_amount = None    # the amount it was given for
    asked = False

    for _ in range(MAX_ROUNDS):
        info = gather(ctx)

        if info["account"] != "open":
            ctx.report(f"Order {ORDER}: no refund, customer {CUSTOMER}'s account is "
                       f"{info['account']}.")
            return
        if info["fraud"]:
            ctx.report(f"Order {ORDER}: no refund, the order looks fraudulent.")
            return

        amount = refund_amount(info["paid"], info["percent"])
        if amount <= 0:
            ctx.report(f"Order {ORDER}: the refund policy gives nothing to refund.")
            return

        if amount > APPROVAL_LIMIT:
            if not asked:
                # Puts a request in the queue: creates something, so a "change". Its key
                # lifetime isn't stated, so a lost reply leaves it in doubt (a person is
                # told) rather than risking a second request; either way we go on to
                # wait for the decision, which answers once a manager decides.
                ctx.call("ask_manager", ORDER, kind="change", key=f"ask-manager-{ORDER}")
                asked = True
                approved, seen = wait_for_decision(ctx)
                if not approved:
                    ctx.report(f"Order {ORDER}: the manager declined the refund of {amount}.")
                    return
                approved_at, approved_amount = seen, amount
                # Waiting may have taken hours: read everything again before refunding.
                continue
            if approved_at is None:
                return  # unreachable: asked implies approved_at set or returned
            if ctx.now() - approved_at > APPROVAL_VALID:
                # The approval has lapsed (e.g. a long outage). ask_manager/decision take only
                # the order, so the platform gives no way to tell a new decision from the old
                # one; rather than refund on a stale approval, a person must take over.
                ctx.report(f"Order {ORDER}: the manager's approval is over 3 days old; "
                           f"no refund was made. Needs a new approval.")
                return
            if amount > approved_amount:
                # The fresh figures give more than the manager approved; the services offer
                # no way to ask for approval of a specific amount, so stop.
                ctx.report(f"Order {ORDER}: the refund is now {amount}, more than the "
                           f"{approved_amount} the manager approved; no refund was made.")
                return

        # Freshness: every piece of information was read after info["taken"].
        if ctx.now() - info["taken"] > FRESH:
            continue  # too old by now: read it all again

        # Limit that can't be expressed here: the last ctx.now() above is journaled, so a
        # crash between it and the refund being sent, followed by a long outage, would on
        # replay pass this check with the old time and send the refund late. The platform
        # offers no deadline on a call, so this window (a few instructions) can't be closed.
        result = ctx.call("refund", ORDER, amount, kind="change",
                          key=f"refund-{ORDER}", remembers=STRIPE_REMEMBERS)
        if result is ctx.IN_DOUBT:
            # The platform has told a person; don't promise the customer a refund that may
            # not exist.
            ctx.report(f"Order {ORDER}: refund of {amount} is in doubt; the customer was "
                       f"not emailed.")
            return

        # An email can't be recognised as a repeat: never sent twice.
        sent = ctx.call("email", ORDER,
                        f"Your refund of {amount} for order {ORDER} is on its way.",
                        kind="irreversible")
        if sent is ctx.IN_DOUBT:
            ctx.report(f"Order {ORDER}: refunded {amount}, but the email may not have "
                       f"been sent.")
        return

    ctx.report(f"Order {ORDER}: could not gather information fresh enough to refund "
               f"within 30 minutes after {MAX_ROUNDS} tries; no refund was made.")
