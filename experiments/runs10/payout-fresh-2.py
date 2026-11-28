"""Pay seller 41 the euro value of 900 US dollars, once finance approves
and the seller's balance covers it, never acting on a balance older than
10 minutes or a rate older than an hour."""

SELLER = 41
DOLLARS = 900
CURRENCY = "USD"

BALANCE_MAX_AGE = 10 * 60  # seconds
RATE_MAX_AGE = 60 * 60  # seconds
STRIPE_KEY_LIFETIME = 24 * 60 * 60  # Stripe remembers request keys for 24 hours

POLL_EVERY = 60  # seconds between asking finance again
NAG_AFTER = 2 * 60 * 60  # tell a person if finance hasn't decided by then
MAX_ROUNDS = 5  # rate moves that force a fresh approval before we give up

# One key for the payment, whatever round it is sent in: a STALE call is
# never sent, so at most one payout request ever reaches Stripe under it,
# and a retry after a lost reply is recognised as a repeat.
PAYOUT_KEY = f"payout-seller{SELLER}-{DOLLARS}{CURRENCY}"


def read(ctx, name, *args):
    """A read that waits until the service answers."""
    answer = ctx.call(name, *args, kind="read")
    while answer is None:
        ctx.sleep(POLL_EVERY)
        answer = ctx.call(name, *args, kind="read")
    return answer


def ask_finance(ctx, amount):
    """Asks finance to approve `amount` euro cents and waits for the
    decision. Returns True, False, or ctx.IN_DOUBT.

    Asking files a request with finance, so it is not a read: it is a
    `set` keyed by seller and amount, so asking again while we wait (and a
    retry after a lost reply) is the same request, not a new one. The task
    doesn't say how long finance remembers keys, so `remembers` is left
    unstated; a lost reply then makes the call in doubt rather than risk a
    second request, and the caller stops.
    """
    key = f"approve-seller{SELLER}-{amount}"
    started = ctx.now()
    nagged = False
    while True:
        answer = ctx.call("approve", SELLER, amount, kind="set", key=key)
        if answer is ctx.IN_DOUBT or answer is True or answer is False:
            return answer
        # None: finance hasn't decided yet.
        if not nagged and ctx.now() - started >= NAG_AFTER:
            ctx.report(
                f"Finance hasn't decided on paying seller {SELLER} "
                f"{amount} euro cents after {NAG_AFTER // 60} minutes; still waiting."
            )
            nagged = True
        ctx.sleep(POLL_EVERY)


def workflow(ctx):
    approved = None  # the largest amount, in euro cents, finance has approved

    for _ in range(MAX_ROUNDS):
        rate = read(ctx, "rate", CURRENCY)
        amount = DOLLARS * rate

        # An approval for a larger amount covers a smaller one; a larger
        # amount than approved (the rate rose) needs finance again.
        if approved is None or amount > approved:
            decision = ask_finance(ctx, amount)
            if decision is ctx.IN_DOUBT:
                ctx.report(
                    f"Couldn't tell whether finance received the request to "
                    f"approve paying seller {SELLER} {amount} euro cents; "
                    f"nothing was paid. Please check with finance."
                )
                return {"paid": False, "reason": "approval in doubt"}
            if not decision:
                ctx.report(
                    f"Finance refused paying seller {SELLER} {amount} euro "
                    f"cents; nothing was paid."
                )
                return {"paid": False, "reason": "refused", "amount": amount}
            approved = amount
            # Approval can take long enough that the rate went stale or
            # moved: read it again before going on.
            continue

        # The balance is read just before paying, so it is fresh.
        balance = read(ctx, "balance", SELLER)
        if balance < amount:
            ctx.report(
                f"Seller {SELLER}'s balance ({balance} euro cents) doesn't "
                f"cover the approved payout of {amount} euro cents; nothing "
                f"was paid."
            )
            return {"paid": False, "reason": "balance", "amount": amount,
                    "balance": balance}

        result = ctx.call(
            "payout", SELLER, amount,
            kind="change",
            key=PAYOUT_KEY,
            remembers=STRIPE_KEY_LIFETIME,
            fresh={"balance": BALANCE_MAX_AGE, "rate": RATE_MAX_AGE},
        )
        if result is ctx.STALE:
            # Not sent: the rate or balance got too old (say, a crash and
            # an outage in between). Read both again and decide afresh.
            continue
        if result is ctx.IN_DOUBT:
            # The platform has already told a person; this says what to look for.
            ctx.report(
                f"The payout of {amount} euro cents to seller {SELLER} may or "
                f"may not have happened (key {PAYOUT_KEY}). Check Stripe "
                f"before paying again."
            )
            return {"paid": None, "reason": "payout in doubt", "amount": amount}
        return {"paid": True, "amount": amount, "result": result}

    ctx.report(
        f"Couldn't pay seller {SELLER}: after {MAX_ROUNDS} rounds the rate "
        f"kept moving or the facts kept going stale. Nothing was paid."
    )
    return {"paid": False, "reason": "gave up"}
