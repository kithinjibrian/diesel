"""Change the shipping address of order 8812: set the new address, void the
old label, buy a new one, and email the customer the new tracking number.

Every step records its progress in ctx.store, so main(ctx) can be started
again from the top at any line after a crash.
"""

ORDER = 8812
LABEL_KEY = f"relabel-{ORDER}"
# How long we trust the carrier to remember a request id. Past this, a retry
# could buy a second label, so a person decides instead.
KEY_MEMORY = 24 * 3_600


def call_retrying(ctx, name, *args, key=None, tries=3):
    """Call a service whose repeat is harmless (reads, writes of a value,
    keyed requests), retrying on an unknown reply."""
    for attempt in range(tries):
        try:
            return ctx.call(name, *args, key=key)
        except ctx.Unknown:
            if attempt == tries - 1:
                raise
            ctx.sleep(30)


def main(ctx):
    store = ctx.store

    # 1. The address from the form, read once and kept, so every later step
    #    (and every restart) uses the same address.
    address = store.get("address")
    if address is None:
        form = call_retrying(ctx, "form", ORDER)
        address = {"street": form["street"], "city": form["city"]}
        store.put("address", address)

    # 2. The old label, remembered before anything else changes. After the new
    #    label is bought the order may point at it, and voiding that one would
    #    cancel the label we just paid for.
    old_label = store.get("old_label")
    if old_label is None:
        rec = call_retrying(ctx, "order", ORDER)
        old_label = rec["label"]
        store.put("old_label", old_label)

    # 3. Set the address: writes a value, so repeating it is harmless.
    if not store.get("address_set"):
        call_retrying(ctx, "set_address", ORDER, address["street"], address["city"])
        store.put("address_set", True)

    # 4. Void the old label: voiding twice does nothing.
    if not store.get("old_voided"):
        call_retrying(ctx, "void_label", old_label)
        store.put("old_voided", True)

    # 5. Buy the new label with a request id naming this action, the same on
    #    every attempt. Remember when it was first asked for: if the carrier
    #    may have forgotten the id, don't risk paying postage twice.
    new = store.get("new_label")
    if new is None:
        asked_at = store.get("label_asked_at")
        if asked_at is None:
            asked_at = ctx.now()
            store.put("label_asked_at", asked_at)
        elif ctx.now() - asked_at > KEY_MEMORY:
            ctx.report(
                f"order {ORDER}: a new shipping label was requested over a day ago "
                f"(request id {LABEL_KEY}) and its result is unknown; check with the "
                "carrier whether it was bought before buying another"
            )
            return
        try:
            rec = call_retrying(ctx, "create_label", ORDER, key=LABEL_KEY)
        except ctx.Unknown:
            # Same key on the next start: bought at most once while the carrier
            # remembers it.
            raise
        new = {"label": rec["label"], "tracking": rec["tracking"]}
        store.put("new_label", new)

    # 6. Email the tracking number: an email can't recognise a repeat, so it is
    #    sent at most once, and a person is told if we can't know whether it went.
    state = store.get("email")
    if state is None:
        store.put("email", "sending")
        try:
            ctx.call(
                "email",
                ORDER,
                f"Your order {ORDER} will ship to {address['street']}, "
                f"{address['city']}. Your new tracking number is {new['tracking']}.",
            )
            store.put("email", "sent")
        except ctx.Unknown:
            store.put("email", "unknown")
            ctx.report(
                f"order {ORDER}: the email with tracking number {new['tracking']} "
                "may not have gone to the customer"
            )
    elif state != "sent" and not store.get("email_reported"):
        ctx.report(
            f"order {ORDER}: the email with tracking number {new['tracking']} "
            "may not have gone to the customer"
        )
        store.put("email_reported", True)
