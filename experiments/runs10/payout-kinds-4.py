"""Pay seller 41 the euro value of 900 US dollars, if finance approves and
the seller's balance covers it.

Rules: never pay on a balance read more than 10 minutes before the payout,
nor at an exchange rate more than an hour old. The amount paid is exactly
the amount finance approved.
"""

SELLER = 41
DOLLARS = 900

BALANCE_MAX_AGE = 10 * 60  # seconds
RATE_MAX_AGE = 60 * 60  # seconds
# Leave room for the approval wait: if the rate is older than this once
# finance has answered, read it again rather than risk it going stale.
RATE_REFRESH_AGE = 50 * 60

POLL_EVERY = 60  # seconds between asks while finance hasn't decided
MAX_ROUNDS = 5  # approval rounds before giving up (each one bothers finance)

STRIPE_REMEMBERS = 24 * 60 * 60  # Stripe keeps request keys for 24 hours


def read_rate(ctx):
    cents = ctx.call("rate", "USD", kind="read")
    return cents, ctx.now()


def wait_for_approval(ctx, amount, round_no):
    """Ask finance to approve `amount`, polling until it decides.

    Every poll carries the same explicit key, so the service treats the
    repeats as the one request rather than filing a new approval each
    time. Answers True, False, or ctx.IN_DOUBT.
    """
    key = "approve-seller-%d-%d-round-%d" % (SELLER, amount, round_no)
    while True:
        # NOTE: how long the approval service remembers keys isn't given,
        # so `remembers` is left out: after a lost reply the platform won't
        # resend and the call comes back in doubt.
        answer = ctx.call("approve", SELLER, amount, kind="change", key=key)
        if answer is ctx.IN_DOUBT:
            return ctx.IN_DOUBT
        if answer is None:
            ctx.sleep(POLL_EVERY)
            continue
        return bool(answer)


def workflow(ctx):
    rate, rate_at = read_rate(ctx)
    amount = DOLLARS * rate

    # Get an approval for an amount whose rate is still fresh. If finance
    # took so long that the rate is getting old, read it again; if the
    # amount moved, the old approval doesn't cover it, so ask again.
    approved_amount = None
    for round_no in range(1, MAX_ROUNDS + 1):
        decision = wait_for_approval(ctx, amount, round_no)
        if decision is ctx.IN_DOUBT:
            ctx.report(
                "Approval request for seller %d (%d euro cents) is in doubt; "
                "payout not made." % (SELLER, amount)
            )
            return "approval in doubt"
        if not decision:
            ctx.report(
                "Finance declined paying seller %d %d euro cents; no payout."
                % (SELLER, amount)
            )
            return "declined"

        if ctx.now() - rate_at <= RATE_REFRESH_AGE:
            approved_amount = amount
            break

        rate, rate_at = read_rate(ctx)
        new_amount = DOLLARS * rate
        if new_amount == amount:
            approved_amount = amount
            break
        amount = new_amount

    if approved_amount is None:
        ctx.report(
            "Could not get an approval for seller %d before the exchange rate "
            "went stale, after %d rounds; no payout." % (SELLER, MAX_ROUNDS)
        )
        return "rate kept going stale"

    # Read the balance last, right before paying, so it is as fresh as it
    # can be.
    balance = ctx.call("balance", SELLER, kind="read")
    balance_at = ctx.now()

    if balance < approved_amount:
        ctx.report(
            "Seller %d's balance (%d euro cents) doesn't cover the approved "
            "payout of %d euro cents; no payout."
            % (SELLER, balance, approved_amount)
        )
        return "balance too low"

    # Check both ages against the clock just before paying.
    #
    # NOTE: this can't be made airtight with what the platform gives. The
    # check and the send are two steps: if the machine crashes after this
    # ctx.now() is journaled but before the payout is sent, a replay sees
    # the old time again, passes the check, and sends the payout for real
    # perhaps two days later (an outage), on a balance and rate older than
    # the rules allow. There is no way to make the payout itself conditional
    # on the time it is actually sent.
    now = ctx.now()
    if now - balance_at > BALANCE_MAX_AGE or now - rate_at > RATE_MAX_AGE:
        ctx.report(
            "Balance or exchange rate for seller %d went stale before the "
            "payout could be made; no payout." % SELLER
        )
        return "stale"

    # One payout per seller for this debt: a fixed key, so a retry after a
    # lost reply is recognised by Stripe as the same request. Past Stripe's
    # 24 hours the platform won't resend and the call is in doubt.
    paid = ctx.call(
        "payout",
        SELLER,
        approved_amount,
        kind="change",
        key="payout-seller-%d-usd-%d" % (SELLER, DOLLARS),
        remembers=STRIPE_REMEMBERS,
    )
    if paid is ctx.IN_DOUBT:
        ctx.report(
            "Payout of %d euro cents to seller %d is in doubt: check Stripe "
            "before paying again." % (approved_amount, SELLER)
        )
        return "payout in doubt"

    return paid
