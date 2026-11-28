"""Pay seller 41 the euro value of 900 US dollars, once, if finance approves
and the seller's balance covers it, never on a balance older than 10 minutes
or a rate older than an hour."""

SELLER = 41
DOLLARS = 900
BALANCE_MAX_AGE = 10 * 60
RATE_MAX_AGE = 60 * 60
POLL_EVERY = 60


def ask_approval(ctx, amount):
    """Ask finance to approve `amount`, and wait for the decision.

    The request is keyed by the amount, so asking again while finance decides
    is a repeat of the same request, not a new one. The task doesn't say how
    long finance's service remembers keys, so no `remembers` is given: after a
    lost reply the call is in doubt and a person is told, rather than risk
    asking finance twice.
    """
    key = "approve-%d-%d" % (SELLER, amount)
    while True:
        answer = ctx.call("approve", SELLER, amount, kind="set", key=key)
        if answer is ctx.IN_DOUBT:
            return ctx.IN_DOUBT
        if answer is not None:
            return answer
        ctx.sleep(POLL_EVERY)


def workflow(ctx):
    # One payout key for the whole workflow, whatever amount it ends at, so
    # the seller can never be paid twice by this run.
    payout_key = "payout-%d-usd-%d" % (SELLER, DOLLARS)
    approved_amount = None

    while True:
        rate = ctx.call("rate", "USD", kind="read")
        if rate is None:
            ctx.sleep(POLL_EVERY)
            continue
        amount = DOLLARS * rate["cents"] if isinstance(rate, dict) else DOLLARS * rate

        # Approval is for an exact amount. If the rate moved since finance
        # approved (say after a long outage), the new amount needs its own
        # approval.
        if amount != approved_amount:
            decision = ask_approval(ctx, amount)
            if decision is ctx.IN_DOUBT:
                ctx.report("Approval request for seller %d (%d cents) is in doubt; "
                           "no payment made." % (SELLER, amount))
                return "in doubt"
            if decision is not True:
                ctx.report("Finance refused paying seller %d %d cents; no payment made."
                           % (SELLER, amount))
                return "refused"
            approved_amount = amount
            # Approval may have taken half an hour: re-read the rate so the
            # payout acts on a recent one.
            continue

        balance = ctx.call("balance", SELLER, kind="read")
        if balance is None:
            ctx.sleep(POLL_EVERY)
            continue
        cents = balance["cents"] if isinstance(balance, dict) else balance
        if cents < amount:
            ctx.report("Seller %d's balance (%d cents) doesn't cover %d cents; "
                       "no payment made." % (SELLER, cents, amount))
            return "insufficient balance"

        paid = ctx.call(
            "payout", SELLER, amount,
            kind="change",
            key=payout_key,
            remembers=24 * 60 * 60,
            fresh={"balance": BALANCE_MAX_AGE, "rate": RATE_MAX_AGE},
        )
        if paid is ctx.STALE:
            # Not sent: read the rate and balance again and retry.
            continue
        if paid is ctx.IN_DOUBT:
            # The platform has already told a person; say what to check.
            ctx.report("Payout of %d cents to seller %d may or may not have happened; "
                       "check Stripe for key %s." % (amount, SELLER, payout_key))
            return "in doubt"
        return paid

# Limits of what can be expressed here:
# - A Stripe payout key is remembered for 24 hours. If a crash is followed by
#   a two-day outage, the platform won't resend the payout (the key has
#   expired) and the call answers IN_DOUBT, which is reported above.
# - The answers' shapes for `rate` and `balance` are not given; both a bare
#   number and a dict with "cents" are accepted.
# - Whether `approve`, asked again with the same key, answers with finance's
#   later decision (rather than its first, empty answer) isn't stated; polling
#   relies on it.
