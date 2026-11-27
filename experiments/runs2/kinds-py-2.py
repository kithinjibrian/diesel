# Refund order 8812 by 400, then record it where support looks.
#
# How each service is called, by what a repeat would do:
#   refund       changes money, takes keys (Stripe, 24 h): same key every attempt,
#                and no blind retry once the key may have expired
#   crm_status   writes a value: calling again is harmless
#   ticket_note  no request ids, every call adds a note: never send twice
#   slack_post   no request ids, every call posts again: never send twice

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"
REFUND_KEY = f"refund-{ORDER}"

# Stripe remembers keys for 24 hours; stop retrying well before that so a
# retry is never treated as a new refund.
KEY_SAFE_WINDOW = 20 * 3_600


def refund(ctx):
    """Refund once. Returns True when the refund is known done, False when a person must check."""
    if ctx.store.get("refund") == "done":
        return True

    # When the first attempt started, kept so a restart doesn't reset the clock.
    started = ctx.store.get("refund_started")
    if started is None:
        started = ctx.now()
        ctx.store.put("refund_started", started)

    while True:
        if ctx.now() - started > KEY_SAFE_WINDOW:
            # The key may have expired at Stripe: a retry could refund twice.
            ctx.report(
                f"the refund of {AMOUNT} for order {ORDER} (key {REFUND_KEY}) may or may not "
                f"have gone through, and is too old to retry safely; check Stripe and finish by hand"
            )
            return False
        try:
            ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY)
            break
        except ctx.Unknown:
            ctx.sleep(60)  # same key on the next attempt: done at most once

    ctx.store.put("refund", "done")
    return True


def crm(ctx):
    if ctx.store.get("crm") == "done":
        return
    while True:
        try:
            ctx.call("crm_status", ORDER, "refunded")
            break
        except ctx.Unknown:
            ctx.sleep(60)  # writing the same status again is harmless
    ctx.store.put("crm", "done")


def send_once(ctx, name, what, service, *args):
    """A call that can't recognise a repeat: sent at most once, reported if unsure."""
    state = ctx.store.get(name)
    if state == "sent":
        return
    if state is None:
        ctx.store.put(name, "sending")
        try:
            ctx.call(service, *args)
            ctx.store.put(name, "sent")
            return
        except ctx.Unknown:
            ctx.store.put(name, "unknown")
    # "sending" after a crash, or "unknown": we can't know whether it went.
    if not ctx.store.get(f"{name}_reported"):
        ctx.report(f"{what} may not have gone; check before sending it again")
        ctx.store.put(f"{name}_reported", True)


def main(ctx):
    # Record the refund only once it is known to have happened.
    if not refund(ctx):
        return

    crm(ctx)

    send_once(
        ctx, "ticket_note",
        f"the note on support ticket {TICKET} about the refund of order {ORDER}",
        "ticket_note", TICKET, f"Order {ORDER} was refunded {AMOUNT}.",
    )

    send_once(
        ctx, "slack_post",
        f"the {CHANNEL} message about the refund of order {ORDER}",
        "slack_post", CHANNEL, f"Order {ORDER} was refunded {AMOUNT}.",
    )
