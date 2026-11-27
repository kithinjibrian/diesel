"""Change the shipping address of order 8812.

Steps, each remembered in the store so a restart skips what is done:
  1. read the new address from the form, and the order's current label
     (before anything can change it);
  2. set the order's address;
  3. void the old label (voiding twice does nothing);
  4. buy a new label, with a request id that names this relabel;
  5. email the customer the new tracking number, never twice.
"""

ORDER = 8812

# The carrier remembers request ids only for a while. Past this gap, a
# retry might buy a second label, so a person decides instead.
KEY_WINDOW = 20 * 3_600


def call_retrying(ctx, name, *args, key=None, attempts=3):
    """Calls a service whose repeat is harmless (reads, writes of a value,
    or keyed requests), retrying an unknown reply a few times. If it still
    has no answer, the Unknown propagates and the program starts again."""
    for i in range(attempts):
        try:
            return ctx.call(name, *args, key=key)
        except ctx.Unknown:
            if i == attempts - 1:
                raise
            ctx.sleep(30)


def main(ctx):
    store = ctx.store

    # 1. The facts this run works from, saved once so every restart uses
    #    the same address and remembers which label was the old one.
    address = store.get("address")
    if address is None:
        form = call_retrying(ctx, "form", ORDER)
        address = {"street": form["street"], "city": form["city"]}
        store.put("address", address)

    old_label = store.get("old_label")
    if old_label is None:
        old_label = call_retrying(ctx, "order", ORDER)["label"]
        store.put("old_label", old_label)

    # 2. Setting the address writes a value: repeating it is harmless.
    if not store.get("address_set"):
        call_retrying(ctx, "set_address", ORDER, address["street"], address["city"])
        store.put("address_set", True)

    # 3. Voiding an already voided label does nothing: repeating is harmless.
    if not store.get("old_voided"):
        call_retrying(ctx, "void_label", old_label)
        store.put("old_voided", True)

    # 4. Buying a label charges postage: always the same request id, and no
    #    blind retry once the carrier may have forgotten it.
    new = store.get("new_label")
    if new is None:
        key = f"relabel-{ORDER}-replaces-{old_label}"
        started = store.get("label_started_at")
        if started is None:
            started = ctx.now()
            store.put("label_started_at", started)
        elif ctx.now() - started > KEY_WINDOW:
            ctx.report(
                f"order {ORDER}: a new shipping label was requested at {started} "
                f"(request id {key}) but its answer was never recorded; it may or "
                "may not have been bought. Check with the carrier before buying "
                "another, and email the customer the tracking number by hand."
            )
            return
        rec = call_retrying(ctx, "create_label", ORDER, key=key)
        new = {"label": rec["label"], "tracking": rec["tracking"]}
        store.put("new_label", new)

    # 5. An email can't recognise a repeat: mark before and after sending.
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
                "may not have gone; check before sending it again"
            )
    elif state != "sent":
        ctx.report(
            f"order {ORDER}: the email with tracking number {new['tracking']} "
            "may not have gone; check before sending it again"
        )
