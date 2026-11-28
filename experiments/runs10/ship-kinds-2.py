"""Ship order 8812 once the warehouse has a slot, then email the customer.

Rules from the task:
- never ship a cancelled order;
- never ship on a status checked more than 15 minutes before.
"""

ORDER = 8812
FRESH = 15 * 60          # a status is good for 15 minutes
POLL = 60                # seconds between asks while waiting for a slot


def workflow(ctx):
    # Wait for a slot. `slot` doesn't answer until the warehouse has one (None
    # until then), so ask again after a pause. While waiting, also watch for a
    # cancellation so a cancelled order stops waiting.
    while True:
        has_slot = ctx.call("slot", ORDER, kind="read")
        if has_slot is True:
            break
        if ctx.call("status", ORDER, kind="read") == "cancelled":
            ctx.report("Order %d was cancelled while waiting for a slot; not shipped." % ORDER)
            return "cancelled"
        ctx.sleep(POLL)

    # Check the status, then ship only while that check is fresh. The time is
    # taken *before* the status is asked, so the age measured is never less
    # than the real age of the answer.
    while True:
        checked_at = ctx.now()
        status = ctx.call("status", ORDER, kind="read")
        if status == "cancelled":
            ctx.report("Order %d was cancelled; not shipped." % ORDER)
            return "cancelled"
        if status != "open":
            # None (no answer yet) or anything unexpected: never ship on it.
            ctx.sleep(POLL)
            continue

        # A second reading of the clock just before shipping. On a replay after
        # a crash (or a two-day outage) this reading is new, not from the
        # journal, unless it had already been recorded, so a status gone stale
        # during the outage is checked again rather than trusted.
        if ctx.now() - checked_at > FRESH:
            continue
        break

    # LIMIT (can't be expressed with what the platform gives): if the machine
    # crashes after the clock reading above is journaled but before `ship` is
    # sent, the replay returns that recorded time and sends `ship` for real
    # later, possibly more than 15 minutes after the status was checked. The
    # platform has no way to make "check the time" and "send" one step, or to
    # pass a deadline to the warehouse, so this window can only be made small,
    # not closed.
    #
    # The warehouse keeps request keys for good, so a retry after a lost reply
    # or a crash is recognised as a repeat and the order is shipped once.
    shipped = ctx.call(
        "ship", ORDER,
        kind="change",
        key="ship-order-%d" % ORDER,
        remembers="forever",
    )
    if shipped is ctx.IN_DOUBT:
        # Shouldn't happen with keys kept forever; the platform has told a
        # person. Don't tell the customer something that may not be true.
        ctx.report("Shipping order %d is in doubt; customer not emailed." % ORDER)
        return "in doubt"

    # An email can't be recognised as a repeat, so it is never sent twice; if
    # its outcome is unknown, the platform tells a person.
    sent = ctx.call(
        "email", ORDER, "Your order %d is on its way." % ORDER,
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        ctx.report("Order %d shipped, but the customer email may not have been sent." % ORDER)
        return "shipped, email in doubt"
    return "shipped"
