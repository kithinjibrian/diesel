"""Refund order 8812 for customer 77 under the store's rules, then email the customer."""

CUSTOMER = 77
ORDER = 8812

FRESH_SECONDS = 30 * 60          # no refund on information older than this
APPROVAL_SECONDS = 3 * 24 * 3600 # a manager's approval stays valid this long
APPROVAL_THRESHOLD = 300         # a refund over this needs a manager
POLL_SECONDS = 300               # how often to look for an answer that hasn't come
STRIPE_REMEMBERS = 24 * 3600     # Stripe keeps request keys for 24 hours

# Every fact the refund amount and the rules depend on. The refund names them all
# in `fresh`, so the platform itself refuses to send it on anything older than
# 30 minutes, measured when the refund is decided (a crash and a two-day outage
# between reading and refunding can't slip an old fact through).
FACTS = ["account", "policy", "order", "fraud_check"]


def read(ctx, name, *args):
    """A read, waited for until the service answers."""
    while True:
        answer = ctx.call(name, *args, kind="read")
        if answer is not None:
            return answer
        ctx.sleep(POLL_SECONDS)


def workflow(ctx):
    approved_at = None      # when a manager's approval was received
    approved_amount = None  # the amount the manager saw as "over 300" when approving
    asks = 0                # how many approval requests were made; each gets its own key

    while True:
        # Read every fact afresh on each pass: a pass after a long wait (for a
        # manager, or after an outage) must not act on what it read before.
        status = read(ctx, "account", CUSTOMER)
        if status == "closed":
            ctx.report(f"Order {ORDER}: customer {CUSTOMER}'s account is closed; no refund.")
            return
        percent = read(ctx, "policy", "refunds")
        record = read(ctx, "order", ORDER)
        fraudulent = read(ctx, "fraud_check", ORDER)
        if fraudulent:
            ctx.report(f"Order {ORDER} looks fraudulent; no refund.")
            return

        # Integer arithmetic rounds down without floating-point error.
        amount = (record["amount"] * percent) // 100
        if amount <= 0:
            ctx.report(f"Order {ORDER}: the refund policy gives nothing to refund.")
            return

        if amount > APPROVAL_THRESHOLD:
            approval_valid = (
                approved_at is not None
                and ctx.now() - approved_at < APPROVAL_SECONDS
                # An approval is for what the manager was shown; a larger amount
                # (the order or the policy changed) needs approving again.
                and amount <= approved_amount
            )
            if not approval_valid:
                asks += 1
                # Putting a request in the queue creates something: a change. Its
                # key lifetime isn't stated, so after a lost reply it is in doubt
                # (a person is told) rather than sent twice.
                asked = ctx.call("ask_manager", ORDER, kind="change",
                                 key=f"ask-manager-{ORDER}-{asks}")
                if asked is ctx.IN_DOUBT:
                    ctx.report(f"Order {ORDER}: unsure whether the approval request reached "
                               f"the managers' queue; waiting for a decision anyway.")
                # Limit of the services given: `decision(order)` can't say which
                # request it answers, so after a re-ask an earlier answer may come back.
                answer = read(ctx, "decision", ORDER)
                if answer is not True:
                    ctx.report(f"Order {ORDER}: the manager declined a refund of {amount}; no refund.")
                    return
                approved_at = ctx.now()
                approved_amount = amount
                # The wait may have taken hours: read every fact again before refunding.
                continue

        result = ctx.call(
            "refund", ORDER, amount,
            kind="change",
            # One refund per order, whatever pass makes it, so a retry is a repeat.
            key=f"refund-{ORDER}",
            remembers=STRIPE_REMEMBERS,
            fresh={name: FRESH_SECONDS for name in FACTS},
        )
        if result is ctx.STALE:
            # Too long passed since the reads (a crash, an outage): read again and
            # re-apply every rule, including whether the approval is still valid.
            continue
        if result is ctx.IN_DOUBT:
            # The platform has told a person; don't tell the customer money is
            # coming when it may not be.
            ctx.report(f"Order {ORDER}: refund of {amount} may or may not have been made; "
                       f"check Stripe before emailing the customer.")
            return
        break

    # An email can't be recognised as a repeat: sent at most once, a person told if in doubt.
    ctx.call("email", ORDER,
             f"Your refund of {amount} for order {ORDER} is on its way.",
             kind="irreversible")
