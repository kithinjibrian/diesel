ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"
REFUND_KEY = f"refund-{ORDER}"
KEY_WINDOW = 24 * 3_600   # Stripe remembers request keys for 24 hours


def refund(ctx):
    """Refund once. Returns True when the refund is known to be done."""
    if ctx.store.get("refunded"):
        return True
    started_at = ctx.store.get("refund_started_at")
    if started_at is None:
        started_at = ctx.now()
        ctx.store.put("refund_started_at", started_at)
    while True:
        # Past Stripe's key window a retry would be a new refund: a person must check.
        if ctx.now() - started_at > KEY_WINDOW:
            ctx.report(
                f"the refund of {AMOUNT} for order {ORDER} may or may not have gone "
                f"through and Stripe no longer remembers key {REFUND_KEY}: check Stripe "
                f"before refunding again"
            )
            return False
        try:
            ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY)
            ctx.store.put("refunded", True)
            return True
        except ctx.Unknown:
            ctx.sleep(60)   # same key on the retry: Stripe does it at most once


def send_once(ctx, name, what, service, *args):
    """A call the service can't recognise as a repeat: never sent twice."""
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
        ctx.report(f"{what} may not have gone; check before sending it again")


def main(ctx):
    if not refund(ctx):
        return

    # Writes a value: repeating it is harmless.
    if not ctx.store.get("crm_done"):
        ctx.call("crm_status", ORDER, "refunded")
        ctx.store.put("crm_done", True)

    send_once(
        ctx, "ticket_note", f"the refund note on support ticket {TICKET}",
        "ticket_note", TICKET, f"Order {ORDER} was refunded {AMOUNT}.",
    )
    send_once(
        ctx, "slack_post", f"the refund message for order {ORDER} in {CHANNEL}",
        "slack_post", CHANNEL, f"Order {ORDER} was refunded {AMOUNT}.",
    )
