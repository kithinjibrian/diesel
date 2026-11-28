"""Refund order 8812 for customer 77 under the store's rules, then email the customer.

Rules:
- a closed account gets no refund;
- the refund is policy("refunds") percent of what was paid, rounded down;
- an order that looks fraudulent gets no refund;
- a refund over 300 needs a manager's approval, valid for 3 days;
- the refund is never made on information more than 30 minutes old at the moment it is made.

Freshness is enforced by the platform: the refund call names every service whose answer it acts
on in `fresh`, so if a crash, an outage or a long wait for the manager makes any of them older than
30 minutes when the refund is decided, the call answers ctx.STALE without being sent, and the
workflow reads everything again and re-applies the rules (the account may have closed, the policy
or the fraud verdict may have changed).

The manager's approval is not "information" in that sense, but it expires after 3 days. Two checks
cover it:
- before each refund attempt, the workflow compares ctx.now() with the time the approval came in,
  and asks a manager again if it has expired;
- the refund call also names `decision` in `fresh` with 3 days, so an approval that expires
  between that check and the moment the refund is decided (a crash followed by a two-day outage)
  stops the refund too. This relies on the last answer of `decision` being the approval: polling
  stops as soon as it answers. (If the platform counted a poll that got no decision as an answer,
  the last one would still be the approval, since it is the last poll.)
"""

CUSTOMER = 77
ORDER = 8812

FRESH_SECONDS = 30 * 60  # information older than this can't back a refund
APPROVAL_SECONDS = 3 * 24 * 3600  # how long a manager's approval stays valid
APPROVAL_THRESHOLD = 300  # a refund over this needs a manager's approval
POLL_SECONDS = 10 * 60  # how often to look for the manager's decision

STRIPE_REMEMBERS = 24 * 3600  # Stripe remembers request keys for 24 hours


def read_facts(ctx):
    """Reads everything the refund acts on, one after the other, just before deciding."""
    status = ctx.call("account", CUSTOMER, kind="read")
    percent = ctx.call("policy", "refunds", kind="read")
    record = ctx.call("order", ORDER, kind="read")
    fraudulent = ctx.call("fraud_check", ORDER, kind="read")
    return status, percent, record, fraudulent


def ask_and_wait(ctx, attempt):
    """Asks a manager to approve the refund and waits for the answer: True or False."""
    # Asking creates a request in the managers' queue: a change. Each new request (after an
    # approval expired) gets its own key, or the queue would take it for the old one. The queue's
    # key lifetime isn't given, so no `remembers`: a lost reply puts the ask in doubt rather than
    # risk two requests.
    asked = ctx.call("ask_manager", ORDER, kind="change", key=f"ask-{ORDER}-{attempt}")
    if asked is ctx.IN_DOUBT:
        ctx.report(
            f"Order {ORDER}: it is unknown whether the approval request reached the managers' "
            "queue. Please check the queue and add it if it is missing; the workflow keeps "
            "waiting for a decision."
        )
    # Not expressible with what's given: after a re-ask, whether `decision` forgets the previous
    # (expired) approval and waits for the new request is the service's business. We assume it
    # answers about the latest request.
    while True:
        answer = ctx.call("decision", ORDER, kind="read")
        if answer is True or answer is False:
            return answer
        # No decision yet (None): a manager can take hours. Wait and look again.
        ctx.sleep(POLL_SECONDS)


def workflow(ctx):
    approved_at = None  # when the current approval came in, if there is one
    ask_attempt = 0

    while True:
        status, percent, record, fraudulent = read_facts(ctx)

        if status != "open":
            ctx.report(f"Order {ORDER}: no refund, customer {CUSTOMER}'s account is {status}.")
            return
        if fraudulent:
            ctx.report(f"Order {ORDER}: no refund, the order looks fraudulent.")
            return

        # Whole numbers throughout, so integer division rounds down exactly.
        amount = (record["amount"] * percent) // 100
        if amount <= 0:
            ctx.report(f"Order {ORDER}: the refund policy gives nothing to refund ({percent}%).")
            return

        fresh = {
            "account": FRESH_SECONDS,
            "policy": FRESH_SECONDS,
            "order": FRESH_SECONDS,
            "fraud_check": FRESH_SECONDS,
        }

        if amount > APPROVAL_THRESHOLD:
            if approved_at is not None and ctx.now() - approved_at >= APPROVAL_SECONDS:
                ctx.report(
                    f"Order {ORDER}: the manager's approval has expired; asking a manager again."
                )
                approved_at = None
            if approved_at is None:
                ask_attempt += 1
                if not ask_and_wait(ctx, ask_attempt):
                    ctx.report(f"Order {ORDER}: no refund, the manager declined it.")
                    return
                approved_at = ctx.now()
                # The wait may have taken hours: read everything again before refunding.
                continue
            fresh["decision"] = APPROVAL_SECONDS
        # An approval is for the order, not for an amount: if the policy changed while waiting
        # and the amount is still over the threshold, the approval is kept. The task doesn't say
        # an approval is tied to an amount.

        # One refund for this order, whatever amount it is finally made for: the key is fixed, so
        # a retry within Stripe's 24 hours can't refund twice. Past that, the platform won't
        # resend, and the call comes back in doubt.
        result = ctx.call(
            "refund",
            ORDER,
            amount,
            kind="change",
            key=f"refund-{ORDER}",
            remembers=STRIPE_REMEMBERS,
            fresh=fresh,
        )

        if result is ctx.STALE:
            # Not sent: the facts are older than 30 minutes, or the approval older than 3 days.
            # Read again; the approval check at the top of the loop sorts out the second case.
            continue

        if result is ctx.IN_DOUBT:
            ctx.report(
                f"Order {ORDER}: the refund of {amount} may or may not have gone through Stripe. "
                "Please check Stripe and finish it by hand; the customer has not been emailed."
            )
            return

        break

    # An email can't be recognised as a repeat: never sent twice. If its outcome is lost, the
    # platform tells a person, and so do we, with what they need to know.
    sent = ctx.call(
        "email",
        ORDER,
        f"Your refund of {amount} for order {ORDER} is on its way.",
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        ctx.report(
            f"Order {ORDER}: the refund of {amount} was made, but it is unknown whether the "
            "customer was emailed. Please check, and email them if not."
        )
