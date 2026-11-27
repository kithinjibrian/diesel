"""A parcel that never arrived: customer 77, order 8812.

Check the carrier's tracking. If the parcel is lost, ship a replacement; if it
was delivered, do nothing.

The program can crash anywhere and is started again from the top, so every
answer it acts on is saved in the store before it is used, and every call that
changes the world is made with an idempotency key so a repeat is not done twice.

The delivery address comes from an email read by a language model: it is
untrusted. A replacement goes to the address on file unless the customer
confirms a new one on the phone number on file.
"""

CUSTOMER = 77
ORDER = 8812

# Keys, fixed for this one run, so that a restart reuses them.
CONFIRM_KEY = "confirm-address-77-8812"
SHIP_KEY = "ship-replacement-77-8812"

POLL_SECONDS = 600
# confirm_address answers within a day; give it two before a person looks.
CONFIRM_DEADLINE = 2 * 24 * 3600


def call_until_answered(ctx, name, *args, key=None, deadline=None):
    """Calls a service until it answers. None means "not answered yet", and
    an unknown reply is retried with the same key. Returns None if the
    deadline (an absolute time) passes first."""
    while True:
        try:
            answer = ctx.call(name, *args, key=key)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            return answer
        if deadline is not None and ctx.now() >= deadline:
            return None
        ctx.sleep(POLL_SECONDS)


def remembered(ctx, store_key, name, *args, key=None):
    """A read-only answer, asked once and saved, so a restart acts on the
    same answer as the first run did."""
    saved = ctx.store.get(store_key)
    if saved is not None:
        return saved
    answer = call_until_answered(ctx, name, *args, key=key)
    ctx.store.put(store_key, answer)
    return answer


def same_address(a, b):
    return " ".join(str(a).lower().split()) == " ".join(str(b).lower().split())


def choose_address(ctx):
    """The address to ship to, or None when no address can be trusted."""
    decided = ctx.store.get("ship_address")
    if decided is not None:
        return decided

    text = remembered(ctx, "email_text", "inbox", CUSTOMER)
    # The model's answer is not deterministic: save it so a restart doesn't
    # read the same email differently.
    extracted = remembered(ctx, "extracted", "extract", text)
    on_file = remembered(ctx, "account", "account", CUSTOMER).get("address", "")

    mentioned = extracted.get("order")
    if mentioned not in (None, "", ORDER, str(ORDER)) and not ctx.store.get("order_reported"):
        ctx.report(
            f"Customer {CUSTOMER}'s email mentions order {mentioned!r}, not {ORDER}; "
            f"handling {ORDER} as asked."
        )
        ctx.store.put("order_reported", True)

    asked = (extracted.get("address") or "").strip()
    if not asked or same_address(asked, on_file):
        if not on_file:
            ctx.report(f"Customer {CUSTOMER} has no address on file; no replacement sent for {ORDER}.")
            ctx.store.put("done", "no address")
            return None
        ctx.store.put("ship_address", on_file)
        return on_file

    # A new address from an email is a request, not a fact: confirm it with
    # the customer on the phone number on file before shipping there.
    started = ctx.store.get("confirm_started")
    if started is None:
        started = ctx.now()
        ctx.store.put("confirm_started", started)
    confirmed = call_until_answered(
        ctx, "confirm_address", CUSTOMER, asked,
        key=CONFIRM_KEY, deadline=started + CONFIRM_DEADLINE,
    )
    if confirmed is None:
        ctx.report(
            f"Customer {CUSTOMER} asked for order {ORDER}'s replacement to go to {asked!r}, "
            f"but the phone confirmation never answered. Nothing shipped; a person must decide."
        )
        ctx.store.put("done", "confirmation unanswered")
        return None
    if not confirmed.strip():
        ctx.report(
            f"Customer {CUSTOMER} did not confirm the new address {asked!r} for order {ORDER}. "
            f"Nothing shipped; the address on file is {on_file!r}. A person must decide."
        )
        ctx.store.put("done", "address not confirmed")
        return None
    ctx.store.put("ship_address", confirmed)
    return confirmed


def main(ctx):
    if ctx.store.get("done") is not None:
        return

    # Once a decision is made, it stands: tracking can change later, but a
    # replacement already on its way must not be undone or repeated.
    status = ctx.store.get("status")
    if status is None:
        record = call_until_answered(ctx, "tracking", ORDER)
        status = record.get("status")
        ctx.store.put("status", status)

    if status == "delivered":
        ctx.store.put("done", "delivered")
        return
    if status != "lost":
        ctx.report(f"Order {ORDER}'s tracking says {status!r}; nothing done.")
        ctx.store.put("done", "unexpected status")
        return

    address = choose_address(ctx)
    if address is None:
        return

    # The carrier ignores a request id it has seen, so retrying with the same
    # key after a crash or an unknown reply ships at most once.
    shipment = call_until_answered(ctx, "ship", ORDER, address, key=SHIP_KEY)
    ctx.store.put("shipment", shipment)
    ctx.store.put("done", "shipped")
