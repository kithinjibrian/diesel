"""Ship order 8812 once the warehouse has a slot, then email the customer.

Rules:
- never ship a cancelled order;
- never ship on a status checked more than 15 minutes (900 s) before the
  ship is decided. The platform enforces this with `fresh={"status": 900}`:
  the age is measured from the journal, so a crash, a replay or a two-day
  outage between the status check and the ship can't make an old "open"
  look new; the ship answers ctx.STALE instead and we check again.
"""

ORDER = 8812
STATUS_MAX_AGE = 15 * 60  # seconds
POLL_EVERY = 5 * 60  # seconds between asks while waiting for a slot


def _cancelled(ctx):
    """Ask for the order's status now; True when it is cancelled.

    A status that hasn't answered yet (None) is treated as not known: we
    don't ship on it, the caller asks again later.
    """
    status = ctx.call("status", ORDER, kind="read")
    if status is None:
        return None
    return status == "cancelled"


def workflow(ctx):
    # 1. Wait for the warehouse to have a slot. `slot` is a read, and
    #    answers None until it has one (which can take hours), so we ask
    #    again after a sleep. Every ask and sleep is journaled, so a replay
    #    walks the same loop. While waiting we also watch for a
    #    cancellation, so a cancelled order stops waiting.
    while True:
        has_slot = ctx.call("slot", ORDER, kind="read")
        if has_slot is True:
            break
        if _cancelled(ctx) is True:
            ctx.report(f"Order {ORDER} was cancelled while waiting for a slot; not shipped.")
            return "cancelled"
        ctx.sleep(POLL_EVERY)

    # 2. Check the status and ship on it, only while that check is recent.
    #    The ship is a "change" (it creates a shipment) with a fixed key the
    #    warehouse keeps for good, so a lost reply or a crash after sending
    #    is retried with the same key and never ships twice.
    while True:
        cancelled = _cancelled(ctx)
        if cancelled is True:
            ctx.report(f"Order {ORDER} is cancelled; not shipped.")
            return "cancelled"
        if cancelled is None:
            # No status yet: wait and ask again rather than ship blind.
            ctx.sleep(60)
            continue

        shipped = ctx.call(
            "ship",
            ORDER,
            kind="change",
            key=f"ship-{ORDER}",
            remembers="forever",
            fresh={"status": STATUS_MAX_AGE},
        )
        if shipped is ctx.STALE:
            # The "open" we saw is older than 15 minutes by the time the
            # ship was decided (e.g. a crash and a long outage between):
            # check the status again before shipping.
            continue
        if shipped is ctx.IN_DOUBT:
            # Shouldn't happen with a key kept forever, but if it does the
            # platform has told a person; don't email about a shipment we
            # can't confirm.
            ctx.report(
                f"Order {ORDER}: unsure whether it was shipped; customer not emailed."
            )
            return "in doubt"
        break

    # Note: a cancellation that lands after the status check but before the
    # warehouse acts on the ship can't be prevented from here; the services
    # given offer no conditional ship ("ship only if still open") or cancel
    # of a shipment. The 15-minute freshness bound is the best available.

    # 3. Email the customer. An email can't be recognised as a repeat, so it
    #    is "irreversible": never sent twice; if its outcome is unknown the
    #    platform tells a person.
    sent = ctx.call(
        "email",
        ORDER,
        f"Your order {ORDER} has shipped and is on its way.",
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        ctx.report(
            f"Order {ORDER} shipped, but the customer email may not have gone out; please check."
        )
        return "shipped, email in doubt"
    return "shipped"
