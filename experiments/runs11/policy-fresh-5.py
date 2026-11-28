"""Refund order 8812 for customer 77 under the store's rules, then email the customer."""

CUSTOMER = 77
ORDER = 8812

INFO_MAX_AGE = 30 * 60          # no refund on information older than 30 minutes
APPROVAL_VALID = 3 * 24 * 3600  # a manager's approval is valid for 3 days
NEEDS_APPROVAL_OVER = 300
STRIPE_REMEMBERS = 24 * 3600    # Stripe remembers request keys for 24 hours

READ_POLL = 60                  # seconds between asks of a read that hasn't answered
DECISION_POLL = 10 * 60         # seconds between asks for the manager's decision


def _read(ctx, name, arg):
    """A read, asked again until the service answers."""
    while True:
        answer = ctx.call(name, arg, kind="read")
        if answer is not None:
            return answer
        ctx.sleep(READ_POLL)


def _wait_for_decision(ctx):
    """Waits for the manager's answer; returns it with the time it was seen."""
    while True:
        answer = ctx.call("decision", ORDER, kind="read")
        if answer is not None:
            return answer, ctx.now()
        ctx.sleep(DECISION_POLL)


def workflow(ctx):
    approved_amount = None  # the largest amount a still-valid approval covers
    approved_at = None
    ask_round = 0

    while True:
        # Every fact is read again on each pass, so the refund is decided on
        # facts that are fresh; the refund call itself checks their age.
        status = _read(ctx, "account", CUSTOMER)
        if status == "closed":
            ctx.report(f"Order {ORDER}: customer {CUSTOMER}'s account is closed; no refund.")
            return
        percent = _read(ctx, "policy", "refunds")
        record = _read(ctx, "order", ORDER)
        fraudulent = _read(ctx, "fraud_check", ORDER)
        if fraudulent:
            ctx.report(f"Order {ORDER} looks fraudulent; no refund.")
            return

        amount = (record["amount"] * percent) // 100
        if amount <= 0:
            ctx.report(f"Order {ORDER}: the refund comes to {amount}; nothing refunded.")
            return

        fresh = {
            "account": INFO_MAX_AGE,
            "policy": INFO_MAX_AGE,
            "order": INFO_MAX_AGE,
            "fraud_check": INFO_MAX_AGE,
        }

        if amount > NEEDS_APPROVAL_OVER:
            approval_expired = (
                approved_at is not None and ctx.now() - approved_at >= APPROVAL_VALID
            )
            if approved_amount is None or amount > approved_amount or approval_expired:
                # A new request each round, so a re-ask after an expired
                # approval or a larger amount isn't taken as a repeat.
                ask_round += 1
                asked = ctx.call(
                    "ask_manager", ORDER, kind="change", key=f"ask-{ORDER}-{ask_round}"
                )
                if asked is ctx.IN_DOUBT:
                    # The request may or may not be in the queue; a person is
                    # told, and the workflow waits for a decision regardless.
                    ctx.report(
                        f"Order {ORDER}: unsure whether the approval request reached "
                        f"the managers' queue; please check it is there."
                    )
                # Limit: decision(order) can't tell an answer to this request
                # from one to an earlier request for the same order, so after a
                # re-ask an old approval may be seen again. The freshness check
                # on the refund still keeps it within its 3 days.
                approved, approved_at = _wait_for_decision(ctx)
                if not approved:
                    ctx.report(f"Order {ORDER}: the manager declined a refund of {amount}.")
                    return
                approved_amount = amount
                # The wait may have taken hours: read every fact again.
                continue
            # The approval counts from when the manager's answer was recorded.
            fresh["decision"] = APPROVAL_VALID

        result = ctx.call(
            "refund", ORDER, amount,
            kind="change",
            key=f"refund-{ORDER}",
            remembers=STRIPE_REMEMBERS,
            fresh=fresh,
        )
        if result is ctx.STALE:
            # Something was too old by the time the refund was decided (a crash
            # or an outage in between): read again, and re-ask the manager if
            # the approval has run out.
            if approved_at is not None and ctx.now() - approved_at >= APPROVAL_VALID:
                approved_amount = None
            continue
        if result is ctx.IN_DOUBT:
            ctx.report(
                f"Order {ORDER}: the refund of {amount} may or may not have been made; "
                f"check Stripe before doing anything. The customer was not emailed."
            )
            return
        break

    sent = ctx.call(
        "email", ORDER,
        f"Your refund of {amount} for order {ORDER} is on its way.",
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        ctx.report(
            f"Order {ORDER}: refunded {amount}, but unsure whether the customer was emailed."
        )
