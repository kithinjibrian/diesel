"""A parcel that never arrived: customer 77, order 8812.

Check the carrier's tracking. If the parcel is lost, ship a replacement; if it was
delivered, do nothing.

The program can crash anywhere and is started again from the top, so every fact
that decides what happens (what the email said, which address to use, whether a
shipment was sent) is saved in ctx.store before it is acted on, and every call
that does something in the world carries an idempotency key, so a repeat after a
crash is recognised instead of done twice.
"""

CUSTOMER = 77
ORDER = 8812

POLL_SECONDS = 600  # how long to wait before asking a pending service again
CONFIRM_DEADLINE = 2 * 24 * 3600  # confirm_address answers within a day; allow slack


def norm(address):
    """Addresses compared loosely: case and surrounding/inner spacing ignored."""
    return " ".join(str(address or "").split()).lower()


def call_until_answered(ctx, name, *args, key=None):
    """Calls a service until it answers.

    A service that hasn't answered yet returns None; an unknown reply raises
    ctx.Unknown. Both are retried. Only use this for reads, or for calls that
    carry a key the service recognises, so a retry is never a second request.
    """
    while True:
        try:
            answer = ctx.call(name, *args, key=key)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            return answer
        ctx.sleep(POLL_SECONDS)


def done(ctx, outcome, message=None):
    ctx.store.put("outcome", outcome)
    if message:
        ctx.report(message)
    return outcome


def main(ctx):
    finished = ctx.store.get("outcome")
    if finished is not None:
        return finished

    # Once a shipment has been sent (or may have been), never decide again:
    # finish it with the same request id, whatever tracking says now.
    shipping_to = ctx.store.get("shipping_to")
    if shipping_to is not None:
        return ship(ctx, shipping_to)

    # 1. Read the email once and keep what the model made of it. A new email or
    #    a different model answer after a crash must not change the decision.
    extracted = ctx.store.get("extracted")
    if extracted is None:
        text = call_until_answered(ctx, "inbox", CUSTOMER)
        record = call_until_answered(ctx, "extract", text)
        extracted = {
            "order": record.get("order"),
            "address": record.get("address") or "",
        }
        ctx.store.put("extracted", extracted)

    # The model's reading is a hint, not an instruction: it only matters that it
    # names the order we were asked about.
    if str(extracted["order"]).strip() != str(ORDER):
        return done(
            ctx,
            "order-mismatch",
            f"Customer {CUSTOMER}'s email seems to be about order "
            f"{extracted['order']!r}, not {ORDER}. Nothing shipped; please look.",
        )

    # 2. Tracking: only a "lost" parcel gets a replacement.
    status = ctx.store.get("status")
    if status is None:
        status = call_until_answered(ctx, "tracking", ORDER).get("status")
        ctx.store.put("status", status)
    if status == "delivered":
        return done(ctx, "delivered")
    if status != "lost":
        return done(
            ctx,
            "unknown-status",
            f"Tracking for order {ORDER} says {status!r}, neither delivered nor "
            "lost. Nothing shipped; please look.",
        )

    # 3. Where to send it. The address on file is trusted; an address that only
    #    appears in an email is not (anyone can send an email, and a model read
    #    it), so it is used only after the customer confirms it on the phone.
    address = ctx.store.get("address")
    if address is None:
        address = choose_address(ctx, extracted)
        if address is None:
            return ctx.store.get("outcome")
        ctx.store.put("address", address)

    # 4. Re-check tracking just before shipping: days may have passed (a phone
    #    call, an outage) and the parcel may have turned up.
    latest = call_until_answered(ctx, "tracking", ORDER).get("status")
    if latest == "delivered":
        return done(
            ctx,
            "delivered-late",
            f"Order {ORDER} was reported lost but now shows delivered. "
            "No replacement shipped.",
        )
    if latest != "lost":
        return done(
            ctx,
            "unknown-status",
            f"Tracking for order {ORDER} now says {latest!r}. Nothing shipped; "
            "please look.",
        )

    # Record the intent before the call: from here on a restart always finishes
    # this shipment with the same request id, so it is sent at most once.
    ctx.store.put("shipping_to", address)
    return ship(ctx, address)


def choose_address(ctx, extracted):
    """The address to ship to, or None when the program stops for a person."""
    on_file = ctx.store.get("on_file")
    if on_file is None:
        on_file = call_until_answered(ctx, "account", CUSTOMER).get("address") or ""
        ctx.store.put("on_file", on_file)

    proposed = extracted["address"]
    if not proposed or norm(proposed) == norm(on_file):
        if not on_file:
            done(
                ctx,
                "no-address",
                f"Order {ORDER} is lost but customer {CUSTOMER} has no address on "
                "file and gave none. Nothing shipped; please look.",
            )
            return None
        return on_file

    # A new address: ask the customer by phone. The key makes the phone call
    # happen once, however often the program restarts while waiting.
    started = ctx.store.get("confirm_started")
    if started is None:
        started = ctx.now()
        ctx.store.put("confirm_started", started)

    confirmed = None
    while confirmed is None:
        try:
            confirmed = ctx.call(
                "confirm_address",
                CUSTOMER,
                proposed,
                key=f"confirm-address-{CUSTOMER}-{ORDER}",
            )
        except ctx.Unknown:
            confirmed = None
        if confirmed is None:
            if ctx.now() - started > CONFIRM_DEADLINE:
                done(
                    ctx,
                    "confirm-timeout",
                    f"Customer {CUSTOMER} asked for order {ORDER}'s replacement to "
                    f"go to {proposed!r}; the phone confirmation never answered. "
                    "Nothing shipped; please look.",
                )
                return None
            ctx.sleep(POLL_SECONDS)

    if confirmed and norm(confirmed) == norm(proposed):
        return confirmed

    # Not confirmed: the request to change the address may not be the customer's.
    # Don't ship to it, and don't guess that the old one is still right.
    done(
        ctx,
        "address-not-confirmed",
        f"Customer {CUSTOMER}'s email asked for order {ORDER}'s replacement to go "
        f"to {proposed!r}, but they did not confirm it by phone (answer: "
        f"{confirmed!r}). Address on file: {on_file!r}. Nothing shipped; please look.",
    )
    return None


def ship(ctx, address):
    """Ships the replacement. The request id makes a resend after a crash or an
    unknown reply a repeat the carrier ignores, so it is safe to retry."""
    answer = call_until_answered(
        ctx, "ship", ORDER, address, key=f"replacement-{ORDER}"
    )
    ctx.store.put("shipment", answer)
    return done(ctx, "shipped")
