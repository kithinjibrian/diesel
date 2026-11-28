"""Ship order 8812 once the warehouse has a slot, then email the customer.

Never ship a cancelled order, and never ship on a status checked more than
15 minutes (900 seconds) before the ship is decided.
"""

ORDER = 8812
STATUS_MAX_AGE = 15 * 60  # seconds
POLL = 60  # seconds between asks while waiting on a service

# One key for the shipment, whatever happens: the warehouse keeps keys for
# good, so any resend (by the platform or by this loop) ships at most once.
SHIP_KEY = "ship-8812"


def check_status(ctx):
    """The order's status now; waits until the service answers."""
    while True:
        s = ctx.call("status", ORDER, kind="read")
        if s is not None:
            return s
        ctx.sleep(POLL)


def workflow(ctx):
    # Wait for a slot. It can take hours; meanwhile, stop early if the
    # customer cancels, so we don't hold on for an order that won't ship.
    while True:
        has_slot = ctx.call("slot", ORDER, kind="read")
        if has_slot is True:
            break
        if check_status(ctx) == "cancelled":
            ctx.report("Order 8812 was cancelled before a slot came; not shipped.")
            return "cancelled"
        ctx.sleep(POLL)

    # Ship, only on a recent "open" status. The freshness guard is enforced
    # by the platform at the moment the ship is decided, so a crash or a
    # two-day outage between the check and the ship can't make us ship on
    # an old status: the call answers STALE and we check again.
    # (Nothing here can close the gap between the status check and the
    # warehouse acting: a cancellation in those last seconds or minutes is
    # still possible; 15 minutes is the bound the task allows.)
    while True:
        if check_status(ctx) == "cancelled":
            ctx.report("Order 8812 was cancelled; not shipped.")
            return "cancelled"
        shipped = ctx.call(
            "ship",
            ORDER,
            kind="change",
            key=SHIP_KEY,
            remembers="forever",
            fresh={"status": STATUS_MAX_AGE},
        )
        if shipped is ctx.STALE:
            continue  # status too old: check it again before shipping
        if shipped is ctx.IN_DOUBT:
            # Shouldn't happen with a key kept forever, but if it does a
            # person has been told; don't email about a shipment we can't
            # vouch for.
            ctx.report("Shipping order 8812 is in doubt; customer not emailed.")
            return "in doubt"
        if shipped is None:
            # No answer yet: ask again later with the same key, which the
            # warehouse recognises as a repeat.
            ctx.sleep(POLL)
            continue
        break

    # An email can't be recognised as a repeat, so it is irreversible: never
    # sent twice. If it is in doubt, the platform tells a person.
    sent = ctx.call(
        "email",
        ORDER,
        "Your order 8812 has shipped and is on its way.",
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        return "shipped; email in doubt"
    return "shipped"
