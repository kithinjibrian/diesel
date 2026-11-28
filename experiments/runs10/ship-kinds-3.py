"""Ship order 8812 once the warehouse has a slot for it, then email the customer.

Never ship a cancelled order, and never ship on a status checked more than
15 minutes before the shipment is sent.
"""

ORDER = 8812
MAX_STATUS_AGE = 15 * 60  # seconds a status check stays good for shipping
SLOT_POLL = 5 * 60        # how long to wait between asks for a slot
STATUS_RETRY = 60         # how long to wait when the status gives no answer


def wait_for_slot(ctx):
    # The warehouse doesn't answer until it has a slot, which can take hours;
    # an unanswered call returns None, so ask again after a while. Each ask is
    # its own journal step, so a replay walks the same sequence.
    while True:
        answer = ctx.call("slot", ORDER, kind="read")
        if answer is True:
            return
        ctx.sleep(SLOT_POLL)


def fresh_status(ctx):
    """Check the order's status; answer (status, time the check started)."""
    while True:
        # Take the time before asking, so the age we measure is never less
        # than the status's real age.
        checked_at = ctx.now()
        status = ctx.call("status", ORDER, kind="read")
        if status in ("open", "cancelled"):
            return status, checked_at
        ctx.sleep(STATUS_RETRY)


def workflow(ctx):
    wait_for_slot(ctx)

    while True:
        status, checked_at = fresh_status(ctx)
        if status == "cancelled":
            ctx.report("Order %d was cancelled before it shipped; not shipping." % ORDER)
            return "cancelled"

        # Read the clock right before shipping. If a crash and a long outage
        # fell between the status check and here, this reading is a fresh step
        # and shows the real gap, so a stale status is checked again.
        about_to_ship = ctx.now()
        if about_to_ship - checked_at <= MAX_STATUS_AGE:
            break
        # The status is too old to ship on: check it again.

    # LIMIT: if the machine crashes after the clock reading above is journaled
    # but before the ship request is sent, a replay returns that recorded
    # reading and the recorded "open" status, and the request goes out for
    # real perhaps days later (an outage can last two days). Nothing on this
    # platform can read the true time on replay or make the warehouse refuse a
    # request based on when its status was checked, so this narrow window
    # can't be closed from the workflow; it is kept as small as it can be by
    # sending the request immediately after the clock reading.
    #
    # The warehouse takes request keys and keeps them for good, so shipping is
    # a "change" with a fixed key: a retry after a lost reply is recognised as
    # a repeat and the order is shipped once.
    shipped = ctx.call(
        "ship", ORDER, kind="change", key="ship-order-%d" % ORDER, remembers="forever"
    )
    if shipped is ctx.IN_DOUBT:
        # The platform has already told a person; don't email a customer about
        # a shipment we can't confirm.
        ctx.report("Order %d: shipping is in doubt; the customer was not emailed." % ORDER)
        return "ship-in-doubt"

    # The email service takes no keys, so a repeat can't be recognised: it is
    # irreversible, never sent twice, and a person is told if it's in doubt.
    emailed = ctx.call(
        "email", ORDER, "Your order %d is on its way." % ORDER, kind="irreversible"
    )
    if emailed is ctx.IN_DOUBT:
        return "shipped-email-in-doubt"
    return "shipped"
