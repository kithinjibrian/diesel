"""Ship order 8812 once the warehouse has a slot, then email the customer.

Never ship a cancelled order, and never ship on a status checked more than
15 minutes before.
"""

ORDER = 8812
FRESH = 15 * 60  # a status older than this may not be shipped on
POLL = 60  # seconds between asks of a service that hasn't answered yet


def wait_for_slot(ctx):
    # slot() doesn't answer until the warehouse has one, which can take
    # hours; a read is free to ask again.
    while True:
        answer = ctx.call("slot", ORDER, kind="read")
        if answer is True:
            return
        ctx.sleep(POLL)


def fresh_status(ctx):
    """The order's status and how old it is, taken as close to the ship as
    the platform allows."""
    while True:
        # The time is read *before* the status is asked, so the status is
        # at least this recent.
        asked_at = ctx.now()
        status = ctx.call("status", ORDER, kind="read")
        if status is None or status is ctx.IN_DOUBT:
            ctx.sleep(POLL)
            continue
        # A fresh reading of the clock right before shipping. If the machine
        # crashed after the status was recorded and the workflow came back
        # days later (an outage), this reading is new, not replayed, so it
        # sees that the status has gone stale and asks again.
        now = ctx.now()
        if now - asked_at > FRESH:
            continue
        return status


def workflow(ctx):
    wait_for_slot(ctx)

    while True:
        status = fresh_status(ctx)
        if status == "cancelled":
            ctx.report(f"Order {ORDER} was cancelled; it was not shipped.")
            return "cancelled"
        if status != "open":
            ctx.report(f"Order {ORDER} has an unexpected status {status!r}; "
                       "it was not shipped.")
            return "unknown status"

        # Shipping creates something in the world, so it is a "change". The
        # warehouse keeps request keys for good, so a retry after a lost
        # reply or a crash is recognised as a repeat and never ships twice.
        #
        # Limit that can't be expressed with what the platform gives: if the
        # machine crashes after the clock reading above is recorded but
        # before the ship request is sent, a replay returns that recorded
        # reading and sends the ship when it comes back, which after an
        # outage may be long after the 15 minutes. There is no way to tie the
        # freshness check to the moment the request actually leaves, nor to
        # make the warehouse refuse a request older than a deadline.
        shipped = ctx.call("ship", ORDER, kind="change",
                           key=f"ship-{ORDER}", remembers="forever")
        if shipped is ctx.IN_DOUBT:
            # Shouldn't happen with a key kept for good, but if it does the
            # platform has told a person; don't tell the customer it's on
            # its way when we don't know that it is.
            ctx.report(f"Order {ORDER}: unknown whether it shipped; the "
                       "customer was not emailed.")
            return "in doubt"
        break

    # An email can't be recognised as a repeat, so it is irreversible: never
    # sent twice; if its outcome is unknown, the platform tells a person.
    sent = ctx.call("email", ORDER,
                    f"Your order {ORDER} has shipped and is on its way.",
                    kind="irreversible")
    if sent is ctx.IN_DOUBT:
        return "shipped, email in doubt"
    return "shipped"
