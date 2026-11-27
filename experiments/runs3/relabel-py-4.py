"""Change the shipping address of order 8812.

Update the address, cancel the old label, buy a new one, and email the
customer the new tracking number. Safe to start again at any line.
"""

ORDER = 8812
LABEL_KEY = f"label-{ORDER}"
# The carrier remembers request ids only for a while; past this, a retry
# could buy a second label, so a person must look instead.
KEY_LIFETIME = 20 * 3_600


def main(ctx):
    # 1. The new address, kept so every run uses the same one.
    address = ctx.store.get("address")
    if address is None:
        form = ctx.call("form", ORDER)
        address = {"street": form["street"], "city": form["city"]}
        ctx.store.put("address", address)

    # 2. Remember the old label before anything can replace it: after the
    #    new label is bought, the order's record names the new one.
    if ctx.store.get("old_label_known") is None:
        old_label = ctx.call("order", ORDER)["label"]
        ctx.store.put("old_label", old_label)
        ctx.store.put("old_label_known", True)
    old_label = ctx.store.get("old_label")

    # 3. Set the address; writing the same value again is harmless.
    if not ctx.store.get("address_set"):
        ctx.call("set_address", ORDER, address["street"], address["city"])
        ctx.store.put("address_set", True)

    # 4. Cancel the old label; cancelling twice does nothing.
    if not ctx.store.get("old_voided"):
        if old_label is not None:
            ctx.call("void_label", old_label)
        ctx.store.put("old_voided", True)

    # 5. Buy the new label, once, under a fixed request id.
    new = ctx.store.get("new_label")
    if new is None:
        requested_at = ctx.store.get("label_requested_at")
        if requested_at is None:
            requested_at = ctx.now()
            ctx.store.put("label_requested_at", requested_at)
        elif ctx.now() - requested_at > KEY_LIFETIME:
            ctx.report(
                f"a new shipping label for order {ORDER} was requested long ago and "
                "may have been bought; check with the carrier before buying another"
            )
            return
        result = None
        for _ in range(3):
            try:
                result = ctx.call("create_label", ORDER, key=LABEL_KEY)
                break
            except ctx.Unknown:
                continue  # same key: the carrier buys at most one label
        if result is None:
            # A last attempt, uncaught: if it is unknown too, the program
            # crashes and the next run retries under the same request id.
            result = ctx.call("create_label", ORDER, key=LABEL_KEY)
        new = {"label": result["label"], "tracking": result["tracking"]}
        ctx.store.put("new_label", new)

    # 6. Email the tracking number, never twice.
    state = ctx.store.get("email")
    if state is None:
        ctx.store.put("email", "sending")
        try:
            ctx.call(
                "email",
                ORDER,
                f"Your order {ORDER} will ship to its new address. "
                f"Your new tracking number is {new['tracking']}.",
            )
            ctx.store.put("email", "sent")
        except ctx.Unknown:
            ctx.store.put("email", "unknown")
            ctx.report(f"the tracking email for order {ORDER} may not have gone")
    elif state != "sent":
        ctx.report(f"the tracking email for order {ORDER} may not have gone")
