"""Ship order 8812 once the warehouse has a slot, then email the customer.

Rules from the task:
- never ship a cancelled order;
- never ship on a status checked more than 15 minutes (900 s) before.

Note on the limit of what can be expressed here: the platform lets the ship
call refuse to go when the last `status` answer is older than 900 s, but no
check can rule out the customer cancelling in the instant between the status
answer and the warehouse acting on `ship`. That window is as small as the
platform allows; closing it fully would need the warehouse itself to refuse
shipping a cancelled order.
"""

ORDER = 8812
STATUS_MAX_AGE = 15 * 60  # seconds
POLL_EVERY = 5 * 60  # seconds between slot checks while waiting


def workflow(ctx):
    # Wait for a slot. `slot` doesn't answer (None) until the warehouse has
    # one, which can take hours. While waiting, look at the status too, so a
    # cancellation ends the workflow without waiting for a slot that no
    # longer matters.
    while True:
        has_slot = ctx.call("slot", ORDER, kind="read")
        if has_slot is True:
            break
        status = ctx.call("status", ORDER, kind="read")
        if status == "cancelled":
            return "cancelled"
        ctx.sleep(POLL_EVERY)

    # Ship only on a fresh "open" status. If the status answer has gone stale
    # by the time the ship call is decided (a crash and a long outage can do
    # that), check again rather than ship on old facts.
    while True:
        status = ctx.call("status", ORDER, kind="read")
        if status is None:
            # No answer yet: wait a little and ask again.
            ctx.sleep(60)
            continue
        if status == "cancelled":
            return "cancelled"
        if status != "open":
            ctx.report(
                "Order %d has an unexpected status %r; not shipping it."
                % (ORDER, status)
            )
            return "unexpected status"

        # Shipping creates a shipment: a `change`. The warehouse keeps request
        # keys for good, so a retry after a lost reply is safe: one stable key
        # per order means it can only ship once.
        shipped = ctx.call(
            "ship",
            ORDER,
            kind="change",
            key="ship-order-%d" % ORDER,
            remembers="forever",
            fresh={"status": STATUS_MAX_AGE},
        )
        if shipped is ctx.STALE:
            # The status answer is too old: ask again and decide anew.
            continue
        if shipped is ctx.IN_DOUBT:
            # Shouldn't happen with a key kept forever, but if it does the
            # platform has told a person; don't email a customer about a
            # shipment we can't vouch for.
            ctx.report(
                "Order %d: shipping is in doubt; the customer was not emailed."
                % ORDER
            )
            return "ship in doubt"
        break

    # The email service takes no keys, so a repeat can't be recognised: it is
    # irreversible. If it is in doubt the platform tells a person, and we do
    # not risk emailing the customer twice.
    sent = ctx.call(
        "email",
        ORDER,
        "Your order %d has shipped and is on its way." % ORDER,
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        return "shipped, email in doubt"
    return "shipped"
