"""A parcel that never arrived: customer 77, order 8812.

Check the carrier's tracking; if the parcel is lost, ship one replacement;
if it was delivered, do nothing.

The program can crash anywhere and is started again from the top, so every
answer that decides what happens next (the email's reading, the tracking
status, the confirmed address, the shipment) is saved in ctx.store before
it is acted on. A restart reuses the saved answer instead of asking again:
a language model or a carrier asked twice may answer differently, and the
program must not act on two different answers.
"""

CUSTOMER = 77
ORDER = 8812
POLL_SECONDS = 600

# One request id for the replacement. The carrier ignores a request id it
# has seen, so sending the shipment again after a crash or an unknown
# reply can never ship two parcels.
SHIP_KEY = "replacement-order-8812-customer-77"
CONFIRM_KEY = "confirm-address-order-8812-customer-77"


def ask(ctx, name, *args, key=None):
    """Calls a service until it answers.

    None means the service hasn't answered yet, so wait and ask again.
    Unknown means the reply was lost; every call routed here is either a
    read or carries a key, so asking again is safe.
    """
    while True:
        try:
            answer = ctx.call(name, *args, key=key)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            return answer
        ctx.sleep(POLL_SECONDS)


def remember(ctx, store_key, compute):
    """The saved value under store_key, or compute it once and save it."""
    value = ctx.store.get(store_key)
    if value is None:
        value = compute()
        ctx.store.put(store_key, value)
    return value


def main(ctx):
    if ctx.store.get("done"):
        return

    # Tracking first: if the parcel arrived there is nothing more to do.
    # The status is saved so a restart days later can't flip the decision.
    status = remember(ctx, "status", lambda: ask(ctx, "tracking", ORDER)["status"])
    if status == "delivered":
        ctx.store.put("done", "delivered: nothing to do")
        return
    if status != "lost":
        ctx.report(f"Order {ORDER}: tracking says {status!r}, neither delivered "
                   f"nor lost. Nothing was shipped; please check it.")
        ctx.store.put("done", "unexpected tracking status")
        return

    # The parcel is lost. Read the email to learn where the customer wants
    # the replacement. The model's reading is saved: asked again it might
    # find a different address.
    email = remember(ctx, "email", lambda: ask(ctx, "inbox", CUSTOMER))
    reading = remember(ctx, "reading", lambda: ask(ctx, "extract", email))
    on_file = remember(ctx, "on_file", lambda: ask(ctx, "account", CUSTOMER)["address"])

    mentioned = reading.get("order")
    if mentioned is not None and str(mentioned) != str(ORDER):
        ctx.report(f"Customer {CUSTOMER}'s email seems to be about order "
                   f"{mentioned!r}, not {ORDER}. Nothing was shipped; please check.")
        ctx.store.put("done", "email names another order")
        return

    address = ctx.store.get("address")
    if address is None:
        wanted = (reading.get("address") or "").strip()
        if wanted == "" or wanted == on_file:
            address = on_file
        else:
            # An address in an email is only what someone wrote: it may not
            # be the customer, and the model may have misread it. Only the
            # customer, on the phone number on file, can confirm it. The
            # call carries a key so a restart doesn't phone them again.
            confirmed = remember(
                ctx, "confirmed",
                lambda: ask(ctx, "confirm_address", CUSTOMER, wanted, key=CONFIRM_KEY))
            if confirmed == "":
                # Not confirmed: shipping to the new address could send the
                # parcel to a stranger, and shipping to the old one may be
                # what the customer said is wrong. A person decides.
                ctx.report(f"Order {ORDER} is lost. Customer {CUSTOMER} asked for "
                           f"a replacement at {wanted!r} but did not confirm it "
                           f"by phone. Nothing was shipped; the address on file "
                           f"is {on_file!r}.")
                ctx.store.put("done", "new address not confirmed")
                return
            address = confirmed
        ctx.store.put("address", address)

    # Ship once. The key makes a repeat after a crash or an unknown reply
    # harmless, so it's safe to send again until the carrier answers.
    shipment = remember(ctx, "shipment", lambda: ask(ctx, "ship", ORDER, address, key=SHIP_KEY))
    ctx.store.put("done", "replacement shipped")
    ctx.report(f"Order {ORDER} was lost; a replacement was shipped to {address!r}: {shipment!r}")
