"""Change the shipping address of order 8812: set the new address, void the old
label, buy a new one, and email the customer the new tracking number.

Written to be restarted at any line: every step's progress is in ctx.store.
"""

ORDER = 8812
LABEL_KEY = f"relabel-{ORDER}"   # names the one real-world purchase
KEY_LIFETIME = 24 * 3_600        # how long the carrier remembers a request id


def retry(ctx, name, *args, key=None, attempts=5):
    """Call a service whose repeat is harmless (reads, writes of a value, or keyed)."""
    for i in range(attempts):
        try:
            return ctx.call(name, *args, key=key)
        except ctx.Unknown:
            if i == attempts - 1:
                raise
            ctx.sleep(30)


def main(ctx):
    store = ctx.store

    # 1. Remember the old label before anything else: once a new label is
    #    bought, the order's record may name the new one, and voiding "the
    #    current label" then would cancel the label we just paid for.
    old_label = store.get("old_label")
    if old_label is None and not store.get("old_label_read"):
        old_label = retry(ctx, "order", ORDER)["label"]
        store.put("old_label", old_label)
        store.put("old_label_read", True)

    # 2. The new address, from the customer's form. Kept so every attempt uses
    #    the same address.
    address = store.get("address")
    if address is None:
        form = retry(ctx, "form", ORDER)
        address = {"street": form["street"], "city": form["city"]}
        store.put("address", address)

    # 3. Set the address: writing the same value again is harmless.
    if not store.get("address_set"):
        retry(ctx, "set_address", ORDER, address["street"], address["city"])
        store.put("address_set", True)

    # 4. Void the old label: voiding twice does nothing.
    if not store.get("old_voided"):
        if old_label is not None:
            retry(ctx, "void_label", old_label)
        store.put("old_voided", True)

    # 5. Buy the new label, at most once. The carrier recognises a repeat by
    #    its request id, but only for a while: after a long gap a retry could
    #    buy a second label, so a person decides instead.
    new_label = store.get("new_label")
    if new_label is None:
        started = store.get("label_started_at")
        if started is not None and ctx.now() - started > KEY_LIFETIME:
            ctx.report(
                f"order {ORDER}: a new shipping label may or may not have been "
                f"bought (request id {LABEL_KEY}) and the carrier no longer "
                "remembers the request; check the carrier before buying another"
            )
            return
        if started is None:
            store.put("label_started_at", ctx.now())
        try:
            record = retry(ctx, "create_label", ORDER, key=LABEL_KEY)
        except ctx.Unknown:
            ctx.report(
                f"order {ORDER}: no answer from the carrier for request "
                f"{LABEL_KEY}; the new label may or may not exist"
            )
            return
        new_label = {"label": record["label"], "tracking": record["tracking"]}
        store.put("new_label", new_label)

    # 6. Email the customer, never twice: an email can't recognise a repeat.
    state = store.get("email")
    if state is None:
        store.put("email", "sending")
        try:
            ctx.call(
                "email",
                ORDER,
                "Your shipping address has been updated. "
                f"Your new tracking number is {new_label['tracking']}.",
            )
            store.put("email", "sent")
        except ctx.Unknown:
            store.put("email", "unknown")
            ctx.report(
                f"order {ORDER}: the email with the new tracking number "
                f"({new_label['tracking']}) may not have gone"
            )
    elif state != "sent" and not store.get("email_reported"):
        ctx.report(
            f"order {ORDER}: the email with the new tracking number "
            f"({new_label['tracking']}) may not have gone"
        )
        store.put("email_reported", True)
