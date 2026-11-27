ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"
REFUND_KEY = f"refund-{ORDER}"
# Stripe remembers keys for 24 hours; stop retrying with a margin before that.
KEY_WINDOW = 23 * 3_600


def refund(ctx):
    """Refund once. Returns True when the refund is known to be done."""
    if ctx.store.get(f"refunded-{ORDER}"):
        return True
    started = ctx.store.get(f"refund-started-{ORDER}")
    if started is None:
        started = ctx.now()
        ctx.store.put(f"refund-started-{ORDER}", started)
    while True:
        if ctx.now() - started > KEY_WINDOW:
            # The key may be forgotten: a retry could refund twice.
            ctx.report(
                f"the refund of {AMOUNT} for order {ORDER} may or may not have gone "
                f"through, and the idempotency key has expired; check Stripe by hand"
            )
            return False
        try:
            ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY)
            ctx.store.put(f"refunded-{ORDER}", True)
            return True
        except ctx.Unknown:
            ctx.sleep(60)  # same key: at most one refund


def set_crm_status(ctx):
    """Writes a value: repeating it is harmless."""
    if ctx.store.get(f"crm-{ORDER}"):
        return
    while True:
        try:
            ctx.call("crm_status", ORDER, "refunded")
            break
        except ctx.Unknown:
            ctx.sleep(60)
    ctx.store.put(f"crm-{ORDER}", True)


def send_once(ctx, name, what, service, *args):
    """A call that can't recognise a repeat: never sent twice."""
    state = ctx.store.get(name)
    if state is None:
        ctx.store.put(name, "sending")
        try:
            ctx.call(service, *args)
            ctx.store.put(name, "sent")
        except ctx.Unknown:
            ctx.store.put(name, "unknown")
            ctx.report(f"{what} may not have gone; check before sending it again")
    elif state != "sent":
        if not ctx.store.get(f"{name}-reported"):
            ctx.report(f"{what} may not have gone; check before sending it again")
            ctx.store.put(f"{name}-reported", True)


def main(ctx):
    if not refund(ctx):
        return  # a person must settle the refund before it is recorded anywhere

    set_crm_status(ctx)

    text = f"Order {ORDER} was refunded {AMOUNT}."
    send_once(
        ctx, f"note-{TICKET}-{ORDER}",
        f"the refund note on support ticket {TICKET} for order {ORDER}",
        "ticket_note", TICKET, text,
    )
    send_once(
        ctx, f"slack-{ORDER}",
        f"the {CHANNEL} message about the refund of order {ORDER}",
        "slack_post", CHANNEL, text,
    )
