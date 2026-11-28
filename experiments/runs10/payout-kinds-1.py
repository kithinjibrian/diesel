"""Pay seller 41 the euro value of 900 US dollars, once finance approves
and the seller's balance covers it, never on a balance older than 10
minutes or a rate older than an hour."""

SELLER = 41
DOLLARS = 900
RATE_MAX_AGE = 3600       # seconds
BALANCE_MAX_AGE = 600     # seconds
POLL = 300                # seconds between asks while finance decides
STRIPE_REMEMBERS = 24 * 3600


def read_now(ctx, name, *args):
    """A read, asked again until the service answers. Returns (answer, time
    taken before asking), so the age is counted conservatively."""
    while True:
        taken = ctx.now()
        answer = ctx.call(name, *args, kind="read")
        if answer is not None and answer is not ctx.IN_DOUBT:
            return answer, taken
        ctx.sleep(60)


def wait_approval(ctx, amount):
    """Asks finance to approve `amount` and waits for the decision.

    The request is a `set` keyed by seller and amount: asking again with
    the same key is the same request, not a second one, so each poll is
    safe. Finance's key lifetime isn't stated, so no `remembers` is given;
    a lost reply then comes back in doubt, and we simply ask again (the
    same key), which at worst shows finance the same request twice."""
    key = "approve-%d-%d" % (SELLER, amount)
    while True:
        answer = ctx.call("approve", SELLER, amount, kind="set", key=key)
        if answer is True or answer is False:
            return answer
        # None: finance hasn't decided yet. IN_DOUBT: ask again.
        ctx.sleep(POLL)


def workflow(ctx):
    rate, rate_at = read_now(ctx, "rate", "USD")
    amount = DOLLARS * rate
    approved_amount = None

    while True:
        # Finance approves a specific amount; a new rate that changes the
        # amount needs a new approval.
        if approved_amount != amount:
            if not wait_approval(ctx, amount):
                ctx.report("Finance refused paying seller %d %d euro cents; "
                           "nothing was paid." % (SELLER, amount))
                return
            approved_amount = amount

        # Approval can take long (and an outage two days): refresh a stale
        # rate, and go back for approval if the amount moved.
        if ctx.now() - rate_at > RATE_MAX_AGE:
            rate, rate_at = read_now(ctx, "rate", "USD")
            amount = DOLLARS * rate
            continue

        balance, balance_at = read_now(ctx, "balance", SELLER)
        if balance < amount:
            ctx.report("Seller %d's balance (%d euro cents) doesn't cover the "
                       "approved payout of %d; nothing was paid."
                       % (SELLER, balance, amount))
            return

        # Check both ages right before paying. If either is stale (time
        # passed in a crash), start over from the rate.
        now = ctx.now()
        if now - balance_at > BALANCE_MAX_AGE or now - rate_at > RATE_MAX_AGE:
            if now - rate_at > RATE_MAX_AGE:
                rate, rate_at = read_now(ctx, "rate", "USD")
                amount = DOLLARS * rate
            continue
        break

    # Limit of what can be expressed: a crash between the check above and
    # the payout being sent, followed by a long outage, replays the
    # recorded `now` and sends the payout on the old checks. The window is
    # the few instructions between the two steps; the platform offers no
    # way to make the check and the send one step.
    #
    # Only one payout is ever sent, so one fixed key. Stripe remembers it
    # for 24 hours: within that a retry is safe; past it (e.g. a two-day
    # outage after a lost reply) the platform won't resend and the call is
    # in doubt, and a person is told.
    result = ctx.call("payout", SELLER, amount, kind="change",
                      key="payout-%d-usd%d" % (SELLER, DOLLARS),
                      remembers=STRIPE_REMEMBERS)
    if result is ctx.IN_DOUBT:
        ctx.report("Payout of %d euro cents to seller %d may or may not have "
                   "been made; check Stripe before doing anything."
                   % (amount, SELLER))
        return
    return result
