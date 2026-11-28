"""Pay seller 41 the euro value of 900 US dollars, once finance approves and
the seller's balance covers it, never on a balance more than 10 minutes old
or a rate more than an hour old at the moment of paying."""

SELLER = 41
DOLLARS = 900
BALANCE_MAX_AGE = 10 * 60
RATE_MAX_AGE = 60 * 60
POLL = 5 * 60
# How long to wait for finance before giving up on one quote.
APPROVAL_WAIT = 2 * 24 * 60 * 60
# How many times to re-quote when the rate or balance went stale.
MAX_QUOTES = 5
# Stripe keeps request keys for 24 hours.
STRIPE_KEY_LIFETIME = 24 * 60 * 60


def read(ctx, name, *args):
    """A read that waits until the service answers."""
    while True:
        answer = ctx.call(name, *args, kind="read")
        if answer is not None:
            return answer
        ctx.sleep(60)


def ask_finance(ctx, amount):
    """True or False once finance decides; None if no decision in time.

    Asking finance creates an approval request, so it is a "set" keyed by
    the seller and amount: asking again for the same amount is the same
    request, and a different amount (after a re-quote) is a new one. How
    long finance's service remembers keys isn't stated, so no `remembers`
    is given; a lost reply then answers IN_DOUBT (and a person is told).
    Asking again with the same key is harmless, at worst a duplicate
    request for the same payment, so on IN_DOUBT the loop just asks again.
    """
    key = "approve-%d-%d" % (SELLER, amount)
    asked_at = ctx.now()
    while True:
        answer = ctx.call("approve", SELLER, amount, kind="set", key=key)
        if answer is True or answer is False:
            return answer
        # None: not decided yet. IN_DOUBT: unknown whether it arrived.
        if ctx.now() - asked_at > APPROVAL_WAIT:
            return None
        ctx.sleep(POLL)


def workflow(ctx):
    for _ in range(MAX_QUOTES):
        rate = read(ctx, "rate", "USD")
        rate_at = ctx.now()
        amount = DOLLARS * rate

        approved = ask_finance(ctx, amount)
        if approved is None:
            ctx.report("Finance has not decided on paying seller %d %d euro "
                       "cents; nothing was paid." % (SELLER, amount))
            return "no decision"
        if not approved:
            ctx.report("Finance refused paying seller %d %d euro cents; "
                       "nothing was paid." % (SELLER, amount))
            return "refused"

        # The approval can take a while (or the machine can be down for
        # days): a rate over an hour old means a new quote, and the new
        # amount needs its own approval (the same amount reuses the key,
        # so finance's earlier answer stands).
        if ctx.now() - rate_at > RATE_MAX_AGE:
            continue

        balance = read(ctx, "balance", SELLER)
        balance_at = ctx.now()
        if balance < amount:
            ctx.report("Seller %d's balance (%d) doesn't cover %d euro cents;"
                       " nothing was paid." % (SELLER, balance, amount))
            return "insufficient balance"

        # Check both ages right before paying, with a fresh reading of the
        # clock. Limit: a crash after this reading but before the payout is
        # sent replays this reading, so a payout could still go out after a
        # long outage on data older than allowed; the platform gives no way
        # to tie a check of the clock to the sending of a call.
        now = ctx.now()
        if now - balance_at > BALANCE_MAX_AGE or now - rate_at > RATE_MAX_AGE:
            continue

        # One key for this debt, whatever the amount, so a seller is never
        # paid twice through a re-quote. Stripe remembers it 24 hours; a
        # retry past that (say after a two-day outage) isn't sent and the
        # call answers IN_DOUBT instead.
        result = ctx.call("payout", SELLER, amount, kind="change",
                          key="payout-%d-usd-%d" % (SELLER, DOLLARS),
                          remembers=STRIPE_KEY_LIFETIME)
        if result is ctx.IN_DOUBT:
            ctx.report("Payout of %d euro cents to seller %d may or may not "
                       "have been made; check Stripe before doing anything."
                       % (amount, SELLER))
            return "in doubt"
        return result

    ctx.report("Could not pay seller %d: the rate or balance kept going stale "
               "before the payout; nothing was paid." % SELLER)
    return "gave up"
