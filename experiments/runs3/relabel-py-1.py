"""Change the shipping address of order 8812.

Steps, each remembered in the store so a restart picks up where it left off:
1. read the customer's form once and keep the address;
2. remember the order's current (old) label before anything changes it;
3. set the new address (writes a value: safe to repeat);
4. void the old label (voiding twice does nothing: safe to repeat);
5. buy a new label with an idempotency key (the carrier ignores a repeat);
6. email the tracking number exactly once (email can't recognise a repeat).
"""

ORDER = 8812
LABEL_KEY = f"create-label-{ORDER}"
# The carrier only remembers request ids for a while; past this, a retry
# could buy a second label, so a person decides instead.
KEY_WINDOW = 20 * 3_600


def safe_call(ctx, name, *args, attempts=5):
    """Call a service whose repeat is harmless (a read, or writing a value)."""
    for i in range(attempts):
        try:
            return ctx.call(name, *args)
        except ctx.Unknown:
            if i == attempts - 1:
                raise
            ctx.sleep(30)


def main(ctx):
    store = ctx.store

    # 1. The address from the form, read once so every restart uses the same one.
    address = store.get("address")
    if address is None:
        form = safe_call(ctx, "form", ORDER)
        address = {"street": form["street"], "city": form["city"]}
        store.put("address", address)

    # 2. The old label, saved before a new one exists: after a new label is
    # bought the order may point at it, and we must never void the new one.
    old_label = store.get("old_label")
    if old_label is None:
        record = safe_call(ctx, "order", ORDER)
        old_label = record["label"]
        store.put("old_label", old_label)

    # 3. Set the address.
    if not store.get("address_set"):
        safe_call(ctx, "set_address", ORDER, address["street"], address["city"])
        store.put("address_set", True)

    # 4. Cancel the old label.
    if not store.get("old_voided"):
        safe_call(ctx, "void_label", old_label)
        store.put("old_voided", True)

    # 5. Buy the new label, with the same request id on every attempt.
    new = store.get("new_label")
    if new is None:
        first_try = store.get("label_first_try")
        if first_try is None:
            first_try = ctx.now()
            store.put("label_first_try", first_try)
        if ctx.now() - first_try > KEY_WINDOW:
            # The carrier may have forgotten our request id: a retry could
            # charge postage for a second label. A person must check.
            if not store.get("label_reported"):
                ctx.report(
                    f"order {ORDER}: a new shipping label may or may not have been "
                    f"bought (request id {LABEL_KEY}); too long has passed to retry "
                    "safely. Please check with the carrier."
                )
                store.put("label_reported", True)
            return
        for i in range(5):
            try:
                new = ctx.call("create_label", ORDER, key=LABEL_KEY)
                break
            except ctx.Unknown:
                if i == 4 or ctx.now() - first_try > KEY_WINDOW:
                    raise
                ctx.sleep(30)
        new = {"label": new["label"], "tracking": new["tracking"]}
        store.put("new_label", new)

    # 6. Email the tracking number, never twice.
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
                "may not have gone; please check before resending."
            )
            store.put("email_reported", True)
    elif state != "sent" and not store.get("email_reported"):
        ctx.report(
            f"order {ORDER}: the email with tracking number {new['tracking']} "
            "may not have gone; please check before resending."
        )
        store.put("email_reported", True)
