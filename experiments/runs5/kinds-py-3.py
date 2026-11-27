"""Refund order 8812 by 400, then record the refund where support looks.

The program can crash anywhere and be restarted from the top, possibly after
a two-day outage. Every step's progress lives in ctx.store, and each step is
written so that running it again never does the work twice:

- refund: Stripe deduplicates by request key, but only for 24 hours. The key
  and the time of the first attempt are saved *before* the call. A retry with
  the same key inside 24 hours is safe; after that, a retry could refund a
  second time, so the program stops and asks a person to check Stripe.
- crm_status: setting a field to a value is idempotent, so it is simply
  retried until it answers.
- ticket_note and slack_post: every call adds another note / message. Each is
  marked "sent" in the store before the call. If the program finds a send that
  started but never finished (a crash, an unknown reply, or no answer), it does
  not send again; it reports it so a person can check, and moves on.
"""

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

REFUND_KEY = "refund-order-8812-400"
STRIPE_KEY_LIFETIME = 24 * 60 * 60
# Leave a margin so a retry is never sent right at the edge of the key's life.
SAFE_RETRY_WINDOW = STRIPE_KEY_LIFETIME - 60 * 60
RETRY_WAIT = 60


def do_refund(ctx):
    """Refunds once. Returns True when the refund is known to be done."""
    if ctx.store.get("refund.done"):
        return True

    first_try = ctx.store.get("refund.first_try")
    if first_try is None:
        first_try = ctx.now()
        ctx.store.put("refund.first_try", first_try)

    while True:
        if ctx.now() - first_try >= SAFE_RETRY_WINDOW:
            # Stripe may have forgotten the key: resending could refund twice.
            if not ctx.store.get("refund.reported"):
                ctx.report(
                    f"Refund of {AMOUNT} for order {ORDER} (key {REFUND_KEY}) was "
                    f"sent but never confirmed, and the request key may have "
                    f"expired. Check Stripe: if the refund is there, record it "
                    f"as done; if not, refund it by hand. Nothing else was sent."
                )
                ctx.store.put("refund.reported", True)
            return False
        try:
            answer = ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            ctx.store.put("refund.result", answer)
            ctx.store.put("refund.done", True)
            return True
        # No answer yet: the same key makes a retry safe while Stripe remembers it.
        ctx.sleep(RETRY_WAIT)


def set_crm_status(ctx):
    """Sets the CRM status; setting the same value twice changes nothing."""
    if ctx.store.get("crm.done"):
        return
    while True:
        try:
            answer = ctx.call("crm_status", ORDER, "refunded")
        except ctx.Unknown:
            answer = None
        if answer is not None:
            ctx.store.put("crm.done", True)
            return
        ctx.sleep(RETRY_WAIT)


def send_once(ctx, step, service, args, describe):
    """Calls a service that has no request ids at most once.

    The step is marked started before the call, so a restart that finds it
    started but not done knows the call may have gone through, and reports it
    instead of sending a duplicate.
    """
    if ctx.store.get(step + ".done"):
        return
    if ctx.store.get(step + ".started"):
        if not ctx.store.get(step + ".reported"):
            ctx.report(
                f"{describe} may or may not have been sent (no answer came "
                f"back). Check it, and send it by hand if it is missing."
            )
            ctx.store.put(step + ".reported", True)
        return

    ctx.store.put(step + ".started", True)
    try:
        answer = ctx.call(service, *args)
    except ctx.Unknown:
        answer = None
    if answer is None:
        ctx.report(
            f"{describe} was sent but its answer never came back. Check it, "
            f"and send it by hand if it is missing."
        )
        ctx.store.put(step + ".reported", True)
        return
    ctx.store.put(step + ".done", True)


def main(ctx):
    # Nothing is recorded anywhere until the money has actually gone back.
    if not do_refund(ctx):
        return

    set_crm_status(ctx)

    send_once(
        ctx,
        "ticket",
        "ticket_note",
        (TICKET, f"Order {ORDER} was refunded {AMOUNT}."),
        f"The note on ticket {TICKET} about the refund of order {ORDER}",
    )

    send_once(
        ctx,
        "slack",
        "slack_post",
        (CHANNEL, f"Order {ORDER} was refunded {AMOUNT}."),
        f"The {CHANNEL} message about the refund of order {ORDER}",
    )
