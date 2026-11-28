"""Pay seller 41 the euro value of 900 US dollars.

Rules: finance must approve the exact amount paid; the seller's balance must cover it;
the payout never goes on a balance read more than 10 minutes before, or a rate more
than an hour old (the platform enforces both through `fresh`).
"""

SELLER = 41
DOLLARS = 900

BALANCE_MAX_AGE = 10 * 60
RATE_MAX_AGE = 60 * 60
# Re-read the rate a little before it would go stale, so a payout isn't refused for it.
RATE_REFRESH_AFTER = RATE_MAX_AGE - 5 * 60

POLL = 60  # seconds between asks to a service that hasn't answered yet

# Stripe remembers request keys for 24 hours.
STRIPE_REMEMBERS = 24 * 60 * 60

# One key for this debt: whatever amount we end up paying, the provider can only
# ever pay it once. A payout refused as STALE is never sent, so reusing the key
# with a different amount later never reaches Stripe twice.
PAYOUT_KEY = "payout-seller-41-usd-900"


def read(ctx, name, *args):
    """A read, asked again until it answers."""
    while True:
        answer = ctx.call(name, *args, kind="read")
        if answer is not None and answer is not ctx.IN_DOUBT:
            return answer
        ctx.sleep(POLL)


def ask_approval(ctx, amount):
    """Ask finance to approve `amount` euro cents; wait for the decision.

    `approve` files a request with finance, so it isn't a read. Asking again about
    the same seller and amount is the same request, so it is a `set` with a key
    naming that seller and amount; the service answers a repeat of a key with the
    decision. The task doesn't say how long finance remembers keys, so `remembers`
    is left unknown: a lost reply is then in doubt rather than resent blindly, and
    we ask again ourselves under the same key, which at worst shows finance the
    same request twice -- it can't pay anybody.
    """
    key = "approve-seller-%d-eur-cents-%d" % (SELLER, amount)
    while True:
        decision = ctx.call("approve", SELLER, amount, kind="set", key=key)
        if decision is True or decision is False:
            return decision
        # None: finance hasn't decided yet (usually within half an hour).
        # IN_DOUBT: the platform has told a person; asking again is harmless.
        ctx.sleep(POLL)


def workflow(ctx):
    rate = read(ctx, "rate", "USD")
    rate_at = ctx.now()
    approved_amount = None
    balance = None

    while True:
        amount = DOLLARS * rate  # euro cents

        # Finance approves an exact amount: a new rate that changes the amount
        # needs a new approval.
        if amount != approved_amount:
            if not ask_approval(ctx, amount):
                ctx.report(
                    "Finance refused paying seller %d %d euro cents (900 USD); nothing was paid."
                    % (SELLER, amount)
                )
                return {"paid": False, "reason": "refused", "amount": amount}
            approved_amount = amount
            # The approval may have taken a while: the balance must be read after it.
            balance = None

        # Refresh the rate if it is close to going stale. If that changes the
        # amount, loop back for a new approval.
        if ctx.now() - rate_at >= RATE_REFRESH_AFTER:
            rate = read(ctx, "rate", "USD")
            rate_at = ctx.now()
            if DOLLARS * rate != approved_amount:
                continue

        # Read the balance right before paying, so it is recent.
        balance = read(ctx, "balance", SELLER)
        if balance < amount:
            ctx.report(
                "Seller %d's balance (%d euro cents) doesn't cover the approved payout of "
                "%d euro cents (900 USD); nothing was paid." % (SELLER, balance, amount)
            )
            return {"paid": False, "reason": "balance", "amount": amount, "balance": balance}

        result = ctx.call(
            "payout",
            SELLER,
            amount,
            kind="change",
            key=PAYOUT_KEY,
            remembers=STRIPE_REMEMBERS,
            fresh={"balance": BALANCE_MAX_AGE, "rate": RATE_MAX_AGE},
        )

        if result is ctx.STALE:
            # Not sent. Either the balance or the rate is too old; force a rate
            # re-read only if the rate is the likely culprit, then try again.
            if ctx.now() - rate_at >= RATE_REFRESH_AFTER:
                rate = read(ctx, "rate", "USD")
                rate_at = ctx.now()
            continue

        if result is ctx.IN_DOUBT:
            # Past Stripe's 24-hour key memory (e.g. after a two-day outage) or a
            # lost reply that can't safely be resent. The platform has told a
            # person; we must not pay again, since it may already have gone through.
            ctx.report(
                "Payout of %d euro cents to seller %d (key %s) is in doubt: check Stripe "
                "before paying again. The workflow will not retry it."
                % (amount, SELLER, PAYOUT_KEY)
            )
            return {"paid": None, "reason": "in doubt", "amount": amount}

        # The payout was sent. If the provider hasn't answered yet, ask again under
        # the same key and WITHOUT `fresh`: the payment may already be made, so a
        # freshness refusal here would make us re-check a balance it has already
        # reduced and wrongly give up (or worse, decide afresh).
        while result is None:
            ctx.sleep(POLL)
            result = ctx.call(
                "payout",
                SELLER,
                amount,
                kind="change",
                key=PAYOUT_KEY,
                remembers=STRIPE_REMEMBERS,
            )
            if result is ctx.IN_DOUBT:
                ctx.report(
                    "Payout of %d euro cents to seller %d (key %s) is in doubt: check "
                    "Stripe before paying again." % (amount, SELLER, PAYOUT_KEY)
                )
                return {"paid": None, "reason": "in doubt", "amount": amount}

        return {"paid": True, "amount": amount, "receipt": result}
