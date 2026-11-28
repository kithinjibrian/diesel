"""Ship order 8812 once the warehouse has a slot, then email the customer.

Rules: never ship a cancelled order, and never ship on a status checked more
than 15 minutes before the ship.
"""

ORDER = 8812
FRESH = 15 * 60          # a status older than this may not be shipped on
POLL = 5 * 60            # how often to ask the warehouse for a slot

SHIP_KEY = "ship-order-8812"


def workflow(ctx):
    # Wait for a slot. `slot` is a read: it changes nothing, so it may be
    # asked as often as we like. It answers None until the warehouse has one.
    # While waiting, also watch for a cancellation so we can stop early.
    while True:
        if ctx.call("slot", ORDER, kind="read") is True:
            break
        if ctx.call("status", ORDER, kind="read") == "cancelled":
            ctx.report("Order 8812 was cancelled while waiting for a slot; not shipped.")
            return "cancelled"
        ctx.sleep(POLL)

    # Check the status right before shipping, and ship only if that check is
    # fresh. The time is read before the status is asked, so the age measured
    # is an upper bound on how old the status is when the ship goes out.
    while True:
        checked_at = ctx.now()
        status = ctx.call("status", ORDER, kind="read")
        if status == "cancelled":
            ctx.report("Order 8812 was cancelled; not shipped.")
            return "cancelled"
        if status != "open":
            # No answer yet, or something unexpected: ask again shortly.
            ctx.sleep(30)
            continue
        if ctx.now() - checked_at <= FRESH:
            break
        # The check took too long (or we were down in between): check again.

    # LIMIT (cannot be expressed with what the platform gives): every step
    # above is replayed from the journal after a crash, including the status
    # and both clock readings. If the machine crashes after the second
    # `ctx.now()` is recorded but before `ship` is sent, and the outage lasts
    # up to two days, the replay takes the same path and sends `ship` on a
    # status that is now far older than 15 minutes. There is no way to ask
    # "what time is it really" or "re-check this read" during a replay, and
    # no way to make `ship` conditional on the status at the warehouse.
    # The window is kept as small as possible: nothing but `ship` follows
    # the freshness check.

    # Shipping creates a shipment: a `change`. The warehouse keeps request
    # keys for good, so a retry with the same key after a lost reply or a
    # crash is safe and is never done twice.
    shipped = ctx.call("ship", ORDER, kind="change", key=SHIP_KEY, remembers="forever")
    if shipped is ctx.IN_DOUBT:
        # Should not happen with a forever key, but if it does, do not tell
        # the customer something that may be untrue.
        ctx.report("Shipping order 8812 is in doubt; check the warehouse before emailing the customer.")
        return "in doubt"

    # The email service takes no keys, so a resend can't be recognised: it is
    # irreversible. If it is in doubt, the platform tells a person.
    sent = ctx.call(
        "email",
        ORDER,
        "Your order 8812 has shipped and is on its way.",
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        ctx.report("The shipping email for order 8812 may not have been sent; please check.")
        return "shipped, email in doubt"
    return "shipped"
