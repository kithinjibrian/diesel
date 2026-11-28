"""Ship order 8812 once the warehouse has a slot, then email the customer.

Rules from the task:
- never ship a cancelled order;
- never ship on a status checked more than 15 minutes (900 s) before.
"""

ORDER = 8812
STATUS_MAX_AGE = 15 * 60  # seconds
POLL = 5 * 60  # how long to wait between asks while a service hasn't answered


def wait_for_slot(ctx):
    # The warehouse answers `true` only once it has a slot, which can take
    # hours; until then the call returns None. Ask again after a pause.
    while True:
        has_slot = ctx.call("slot", ORDER, kind="read")
        if has_slot is True:
            return
        ctx.sleep(POLL)


def current_status(ctx):
    while True:
        st = ctx.call("status", ORDER, kind="read")
        if st is not None:
            return st
        ctx.sleep(POLL)


def workflow(ctx):
    wait_for_slot(ctx)

    # Check the status, then ship only if that answer is still recent when
    # the ship call is decided. The platform enforces the 15-minute limit via
    # `fresh`: if the status is too old (e.g. a crash and a two-day outage
    # came between), ship answers STALE without being sent, and we check again.
    while True:
        st = current_status(ctx)
        if st == "cancelled":
            ctx.report(f"Order {ORDER} was cancelled; it was not shipped.")
            return "cancelled"
        if st != "open":
            ctx.report(
                f"Order {ORDER} has unexpected status {st!r}; not shipping. "
                "Please look at it."
            )
            return "unknown-status"

        # A shipment can't be undone and must happen once. The warehouse takes
        # request keys and keeps them for good, so this is a "change" with a
        # fixed key and remembers="forever": a lost reply is retried safely.
        shipped = ctx.call(
            "ship",
            ORDER,
            kind="change",
            key=f"ship-{ORDER}",
            remembers="forever",
            fresh={"status": STATUS_MAX_AGE},
        )
        if shipped is ctx.STALE:
            continue  # status too old: check it again before shipping
        break

    if shipped is ctx.IN_DOUBT:
        # Shouldn't happen with a key kept forever, but if it does the
        # platform has already told a person; don't email about a shipment
        # we can't confirm.
        ctx.report(
            f"Order {ORDER}: shipping is in doubt; the customer was not "
            "emailed. Check with the warehouse and email them if it shipped."
        )
        return "ship-in-doubt"

    # Limitation: "never ship on a stale status" is enforced, but a customer
    # can still cancel in the instant between the status answer and the
    # warehouse acting on the ship request; nothing given here (no
    # conditional ship) can close that window entirely.

    # The email service takes no keys, so a repeat can't be recognised:
    # "irreversible" means it is never sent twice; if in doubt, a person is
    # told by the platform.
    sent = ctx.call(
        "email",
        ORDER,
        f"Good news: your order {ORDER} has shipped and is on its way.",
        kind="irreversible",
    )
    if sent is ctx.IN_DOUBT:
        ctx.report(
            f"Order {ORDER} shipped, but it is unknown whether the customer "
            "was emailed. Check before emailing them again."
        )
        return "shipped-email-in-doubt"

    return "shipped"
