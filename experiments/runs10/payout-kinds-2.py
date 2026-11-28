"""Pay seller 41 the euro value of 900 US dollars, once, if finance approves
and the seller's balance covers it.

Freshness rules enforced at the moment of paying:
  - the balance was read at most 10 minutes (600 s) before;
  - the exchange rate was read at most an hour (3600 s) before.
"""

SELLER = 41
DOLLARS = 900
CURRENCY = "USD"

BALANCE_MAX_AGE = 10 * 60
RATE_MAX_AGE = 60 * 60
POLL_SECONDS = 60

# Stripe remembers request keys for 24 hours.
STRIPE_REMEMBERS = 24 * 60 * 60


def read_until_answered(ctx, name, *args):
    """A read that hasn't answered yet returns None: wait and ask again."""
    while True:
        value = ctx.call(name, *args, kind="read")
        if value is not None and value is not ctx.IN_DOUBT:
            return value
        ctx.sleep(POLL_SECONDS)


def ask_approval(ctx, amount):
    """Ask finance to approve paying `amount` euro cents; wait for the decision.

    Asking registers a request with finance, so it is a "set" keyed by the
    seller and amount: asking again for the same amount is the same request.
    The task doesn't say whether, or how long, the approval service keeps
    keys, so no `remembers` is given; a lost reply then answers IN_DOUBT.
    Asking again for approval moves no money, so on IN_DOUBT (or no answer
    yet) we simply ask again with the same key.
    """
    key = "approve:%d:%d" % (SELLER, amount)
    while True:
        decision = ctx.call("approve", SELLER, amount, kind="set", key=key)
        if decision is True or decision is False:
            return decision
        # None (finance hasn't decided) or IN_DOUBT: wait and ask again.
        ctx.sleep(POLL_SECONDS)


def workflow(ctx):
    approved_amount = None

    while True:
        # A fresh rate on every pass, so a long wait for finance (or a
        # two-day outage) never leaves us paying on an old rate.
        rate = read_until_answered(ctx, "rate", CURRENCY)
        rate_at = ctx.now()
        amount = DOLLARS * rate  # euro cents

        if amount != approved_amount:
            # Finance approves a specific amount; if the rate moved, the
            # amount moved, and the earlier approval doesn't cover it.
            if not ask_approval(ctx, amount):
                ctx.report(
                    "Finance declined paying seller %d %d euro cents "
                    "(%d USD); nothing was paid." % (SELLER, amount, DOLLARS)
                )
                return {"paid": False, "reason": "declined", "amount": amount}
            approved_amount = amount
            # The approval may have taken a while: start again with a fresh
            # rate before reading the balance.
            continue

        balance = read_until_answered(ctx, "balance", SELLER)
        balance_at = ctx.now()

        if balance < amount:
            ctx.report(
                "Seller %d's balance (%d euro cents) doesn't cover the "
                "approved payout of %d euro cents; nothing was paid."
                % (SELLER, balance, amount)
            )
            return {"paid": False, "reason": "balance", "amount": amount,
                    "balance": balance}

        # Check freshness right before paying. If a sleep or wait slipped in
        # between, go round again rather than pay on stale numbers.
        #
        # Limit: the journal records this reading of the clock. If the machine
        # crashes after it is recorded but before `payout` is sent, and the
        # restart comes days later, the replay sees this old time and the
        # payout is sent late on a balance older than 10 minutes. Nothing in
        # the platform lets a step be "only if sent within N seconds", so this
        # window can't be closed from the workflow; it is as small as it can be.
        now = ctx.now()
        if now - rate_at > RATE_MAX_AGE or now - balance_at > BALANCE_MAX_AGE:
            continue

        # One payment per seller and approved amount. A "change" keyed for
        # Stripe, which keeps keys 24 hours: a retry within that is
        # recognised as a repeat; past it the platform won't resend and the
        # call is in doubt instead of risking a double payment.
        result = ctx.call(
            "payout", SELLER, amount,
            kind="change",
            key="payout:%d:%d" % (SELLER, amount),
            remembers=STRIPE_REMEMBERS,
        )

        if result is ctx.IN_DOUBT:
            # Never pay again: we can't tell whether the first one went
            # through. The platform has told a person; add the details.
            ctx.report(
                "Payout of %d euro cents to seller %d may or may not have "
                "been made (key payout:%d:%d). Check with Stripe before "
                "doing anything; the workflow will not pay again."
                % (amount, SELLER, SELLER, amount)
            )
            return {"paid": None, "reason": "in doubt", "amount": amount}

        return {"paid": True, "amount": amount, "result": result}
