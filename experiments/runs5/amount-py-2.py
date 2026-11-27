"""A cancellation by email, for customer 77.

If the customer's latest email really asks to cancel one of their orders, refund that order
what the customer paid for it (from the order system, never the amount the email mentions) and
reply confirming the cancellation. Otherwise do nothing.

The program is restarted from the top after any crash, so every step's outcome is saved in
ctx.store before the next step depends on it, and every call with an effect carries an
idempotency key so that a repeat after a crash is recognised by the service.
"""

CUSTOMER = 77
POLL_SECONDS = 15 * 60
RETRY_SECONDS = 60
MAX_UNKNOWN_RETRIES = 5

# Store keys. Prefixed with the customer so two runs for different customers never collide.
K = "cancel-77/"


def _call_retrying(ctx, name, *args, key=None):
    """Call a service, retrying a few times when the reply never came.

    Only used for reads and for calls carrying an idempotency key, where a repeat is harmless.
    Returns the answer, or raises ctx.Unknown if it never came.
    """
    for attempt in range(MAX_UNKNOWN_RETRIES):
        try:
            return ctx.call(name, *args, key=key)
        except ctx.Unknown:
            if attempt == MAX_UNKNOWN_RETRIES - 1:
                raise
            ctx.sleep(RETRY_SECONDS)


def _wait_for(ctx, name, *args, key=None):
    """Call a service until it answers (it returns None while it hasn't)."""
    while True:
        try:
            answer = ctx.call(name, *args, key=key)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            return answer
        ctx.sleep(POLL_SECONDS)


def main(ctx):
    store = ctx.store

    if store.get(K + "done"):
        return

    # 1. The email. Saved once: a newer email arriving while we wait for a person must not
    #    change which email this run is about.
    text = store.get(K + "text")
    if text is None:
        text = _call_retrying(ctx, "inbox", CUSTOMER)
        if text is None:
            text = _wait_for(ctx, "inbox", CUSTOMER)
        store.put(K + "text", text)

    # 2. The language model's reading. It is only a hint: the email is written by whoever sent
    #    it, so its claims (the order, the amount) can be wrong or crafted to mislead the model.
    guess = store.get(K + "classify")
    if guess is None:
        guess = _call_retrying(ctx, "classify", text)
        if guess is None:
            guess = _wait_for(ctx, "classify", text)
        store.put(K + "classify", guess)

    # 3. A person decides. Their answer is the order the email really asks to cancel, or 0.
    #    The key ties the question to this run, so a restart asks the same question, not a new
    #    one, and gets the same agent's answer.
    decided = store.get(K + "review")
    if decided is None:
        decided = _wait_for(ctx, "review", text, key=K + "review")
        store.put(K + "review", decided)

    if not decided:
        if guess.get("cancel"):
            ctx.report(
                "Customer %d: the model read a cancellation of order %s, but the support "
                "agent found none. Nothing was done." % (CUSTOMER, guess.get("order"))
            )
        store.put(K + "done", True)
        return

    order_no = decided
    if guess.get("order") != order_no or not guess.get("cancel"):
        ctx.report(
            "Customer %d: the model read %r but the support agent says the email cancels "
            "order %s. Going with the agent." % (CUSTOMER, guess, order_no)
        )

    # 4. What the customer paid, from the order system. The amount in the email is ignored.
    paid = store.get(K + "paid")
    if paid is None:
        record = _call_retrying(ctx, "order", order_no)
        if record is None:
            record = _wait_for(ctx, "order", order_no)
        paid = record["amount"]
        store.put(K + "paid", paid)

    if guess.get("amount") is not None and guess.get("amount") != paid:
        ctx.report(
            "Customer %d: the email mentions %r for order %s, but the customer paid %r. "
            "Refunding %r." % (CUSTOMER, guess.get("amount"), order_no, paid, paid)
        )

    # 5. The refund. The key is fixed per order, so a resend after a crash or an unknown
    #    reply is a repeat the payment provider answers with the first answer, not a second
    #    refund. If the reply still never comes, a person must check: we stop rather than
    #    guess either way.
    if not store.get(K + "refunded"):
        refund_key = K + "refund/%s" % order_no
        try:
            _call_retrying(ctx, "refund", order_no, paid, key=refund_key)
        except ctx.Unknown:
            ctx.report(
                "Customer %d: the refund of %r for order %s got no reply after several "
                "tries (key %s). Check the payment provider; the program will try again "
                "with the same key when restarted." % (CUSTOMER, paid, order_no, refund_key)
            )
            raise
        store.put(K + "refunded", True)

    # 6. The confirmation, only once the refund is known to be done.
    if not store.get(K + "replied"):
        message = (
            "Your order %s has been cancelled and %s has been refunded to you."
            % (order_no, paid)
        )
        reply_key = K + "reply/%s" % order_no
        try:
            _call_retrying(ctx, "reply", CUSTOMER, message, key=reply_key)
        except ctx.Unknown:
            ctx.report(
                "Customer %d: the confirmation email for order %s got no reply after "
                "several tries (key %s). It may or may not have been sent."
                % (CUSTOMER, order_no, reply_key)
            )
            raise
        store.put(K + "replied", True)

    store.put(K + "done", True)
