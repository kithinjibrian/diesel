"""Pay seller 41 the euro value of 900 US dollars, once finance approves it
and the seller's balance covers it.

Rules the payout must keep:
  - the balance it acts on is at most 10 minutes old (600 s);
  - the exchange rate it acts on is at most an hour old (3600 s);
  - finance approved exactly the amount being paid;
  - it is paid at most once.
"""

SELLER = 41
DOLLARS = 900
CURRENCY = "USD"

BALANCE_MAX_AGE = 600     # seconds
RATE_MAX_AGE = 3600       # seconds
STRIPE_REMEMBERS = 24 * 60 * 60

POLL_EVERY = 300          # seconds between asking a service that hasn't answered
APPROVAL_NAG_AFTER = 2 * 60 * 60
MAX_APPROVAL_ASKS = 3
MAX_ROUNDS = 20           # rate/balance rounds before giving up and telling a person

# One payout key for the whole workflow: whatever amount is finally sent,
# Stripe can only ever do one payout for this debt. A call answered STALE is
# never sent, so the key is first used by the payout that actually goes.
PAYOUT_KEY = "payout-seller-41-usd-900"


def read_until_answered(ctx, name, *args):
    """A read, asked again (after a pause) until the service answers."""
    while True:
        answer = ctx.call(name, *args, kind="read")
        if answer is not None:
            return answer
        ctx.sleep(POLL_EVERY)


def wait_for_approval(ctx, amount):
    """Ask finance to approve `amount` and wait for its decision.

    Returns True, False, or None when no decision could be had.
    """
    for ask in range(MAX_APPROVAL_ASKS):
        # Asking creates a request for finance, so it is a "change" with a
        # key: polling with the same key is a repeat of the same request, not
        # a new one. The task doesn't say how long the approval service keeps
        # keys, so `remembers` is left unstated (unknown): after a lost reply
        # the platform won't resend, and the call answers IN_DOUBT. A second
        # approval request only costs finance a duplicate, never money, so
        # then we ask again under a new key.
        # (The reference doesn't say whether a keyed repeat to a service that
        # hasn't decided yet answers None until it decides; we assume it does,
        # i.e. polling with the same key eventually yields the decision.)
        key = "approve-seller-41-%d-ask-%d" % (amount, ask)
        started = ctx.now()
        nagged = False
        while True:
            decision = ctx.call("approve", SELLER, amount, kind="change", key=key)
            if decision is ctx.IN_DOUBT:
                ctx.report(
                    "Approval request for seller 41 (%d euro cents) is in doubt; "
                    "asking finance again. Finance may see a duplicate request." % amount
                )
                break
            if decision is not None:
                return bool(decision)
            if not nagged and ctx.now() - started > APPROVAL_NAG_AFTER:
                ctx.report(
                    "Finance hasn't decided on paying seller 41 %d euro cents "
                    "after two hours; still waiting." % amount
                )
                nagged = True
            ctx.sleep(POLL_EVERY)
    ctx.report(
        "Could not get a decision from finance on paying seller 41 %d euro cents; "
        "nothing was paid." % amount
    )
    return None


def wait_for_payout(ctx, amount, sent_at):
    """The payout was sent but hasn't answered: ask again with the same key.

    A repeat under the same key is the same payout to Stripe, so it needs no
    fresh balance or rate. Past Stripe's 24 hours a repeat could pay twice, so
    we stop and tell a person instead.
    """
    while True:
        if ctx.now() - sent_at >= STRIPE_REMEMBERS - POLL_EVERY:
            ctx.report(
                "Payout of %d euro cents to seller 41 was sent but never confirmed, "
                "and Stripe will soon forget its key. Check Stripe for key %s "
                "before doing anything." % (amount, PAYOUT_KEY)
            )
            return None
        ctx.sleep(POLL_EVERY)
        result = ctx.call(
            "payout", SELLER, amount,
            kind="change", key=PAYOUT_KEY, remembers=STRIPE_REMEMBERS,
        )
        if result is ctx.IN_DOUBT:
            ctx.report(
                "Payout of %d euro cents to seller 41 is in doubt: it may or may not "
                "have been paid. Check Stripe for key %s." % (amount, PAYOUT_KEY)
            )
            return None
        if result is not None:
            return result


def workflow(ctx):
    approved_amount = None

    for _ in range(MAX_ROUNDS):
        rate = read_until_answered(ctx, "rate", CURRENCY)
        amount = DOLLARS * rate

        # Finance approves an amount, not a debt: if the rate has moved since,
        # the new amount needs its own approval.
        if amount != approved_amount:
            approved = wait_for_approval(ctx, amount)
            if approved is None:
                return {"paid": False, "reason": "no approval decision"}
            if not approved:
                ctx.report("Finance declined paying seller 41 %d euro cents." % amount)
                return {"paid": False, "reason": "declined", "amount": amount}
            approved_amount = amount
            # The wait may have been long; the payout's freshness check below
            # decides whether the rate is still good enough.

        balance = read_until_answered(ctx, "balance", SELLER)
        if balance < amount:
            ctx.report(
                "Seller 41's balance (%d euro cents) doesn't cover the payout of "
                "%d euro cents; nothing was paid." % (balance, amount)
            )
            return {"paid": False, "reason": "balance too low",
                    "balance": balance, "amount": amount}

        sent_at = ctx.now()
        result = ctx.call(
            "payout", SELLER, amount,
            kind="change", key=PAYOUT_KEY, remembers=STRIPE_REMEMBERS,
            fresh={"balance": BALANCE_MAX_AGE, "rate": RATE_MAX_AGE},
        )

        if result is ctx.STALE:
            # Not sent: the balance or the rate is too old (e.g. finance took a
            # while, or we crashed and were down). Look again from the top;
            # a moved rate means a new amount and a new approval.
            continue
        if result is ctx.IN_DOUBT:
            ctx.report(
                "Payout of %d euro cents to seller 41 is in doubt: it may or may not "
                "have been paid. Check Stripe for key %s." % (amount, PAYOUT_KEY)
            )
            return {"paid": None, "reason": "in doubt", "amount": amount}
        if result is None:
            result = wait_for_payout(ctx, amount, sent_at)
            if result is None:
                return {"paid": None, "reason": "unconfirmed", "amount": amount}

        return {"paid": True, "amount": amount, "receipt": result}

    ctx.report(
        "Could not pay seller 41: the rate or balance kept going stale after "
        "%d tries. Nothing was paid." % MAX_ROUNDS
    )
    return {"paid": False, "reason": "kept going stale"}
