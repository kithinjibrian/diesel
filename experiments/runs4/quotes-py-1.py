"""Buy part 77 from whichever of suppliers 1, 2 and 3 quotes the lowest price
within one hour of when we start asking.

Assumptions (the task does not say these outright):
- `quote(supplier, part)` changes nothing on a repeat: calling it again only asks
  whether the supplier has replied yet, and answers None until it has. So it is
  polled freely, like a lookup.
- The platform does not tell us when a supplier's reply arrived, only when we saw
  it. A quote counts as "in time" if we saw it before the hour was up. If the
  program is down (crash, outage) across the end of the hour, a reply that came in
  time but that we only see afterwards is not counted: we cannot prove it was in
  time, so we decide with what we saw.
"""

PART = 77
SUPPLIERS = [1, 2, 3]
WINDOW = 3_600          # quotes count only within one hour of starting to ask
POLL = 60               # how often to look for replies during the hour
KEY_LIFETIME = 86_400   # don't trust a supplier to remember a request id longer


def main(ctx):
    store = ctx.store

    # The start of the hour survives restarts, so a crash doesn't restart the clock.
    started = store.get("started_at")
    if started is None:
        started = ctx.now()
        store.put("started_at", started)

    # Decide once, and keep the decision: after a restart we must not pick again
    # with a different set of quotes.
    decision = store.get("decision")
    if decision is None:
        collect_quotes(ctx, started)
        decision = decide(ctx)
        store.put("decision", decision)

    if decision["supplier"] is None:
        email_once(ctx, "No supplier quoted a price for part 77 within an hour; nothing was ordered.")
        return

    place_order(ctx, decision["supplier"], decision["price"])


def collect_quotes(ctx, started):
    """Poll every supplier until all have quoted or the hour is up. Each quote is
    saved under its own name as soon as it is seen, with the time it was seen."""
    store = ctx.store
    while True:
        now = ctx.now()
        if now - started > WINDOW:
            return
        pending = [s for s in SUPPLIERS if store.get(f"quote-{s}") is None]
        if not pending:
            return
        for s in pending:
            try:
                price = ctx.call("quote", s, PART)
            except ctx.Unknown:
                continue  # no answer this round; ask again next round
            if price is None:
                continue
            seen = ctx.now()
            if seen - started > WINDOW:
                continue  # arrived after the hour: does not count
            store.put(f"quote-{s}", {"price": price, "seen_at": seen})
        ctx.sleep(POLL)


def decide(ctx):
    """The lowest quote saved in time; ties go to the lower supplier number."""
    best = None
    for s in SUPPLIERS:
        q = ctx.store.get(f"quote-{s}")
        if q is None:
            continue
        if best is None or q["price"] < best["price"]:
            best = {"supplier": s, "price": q["price"]}
    if best is None:
        return {"supplier": None, "price": None}
    return best


def place_order(ctx, supplier, price):
    """The supplier ignores a request id it has seen, so every attempt uses the same
    key, named after the real action. If the first attempt was long ago the
    supplier may have forgotten the key, so a retry could order twice: tell a
    person instead."""
    store = ctx.store
    state = store.get("order")
    if state is not None and state.get("done"):
        return
    key = f"order-part{PART}-supplier{supplier}"

    first = store.get("order_first_at")
    if first is None:
        first = ctx.now()
        store.put("order_first_at", first)
    elif ctx.now() - first > KEY_LIFETIME:
        if not store.get("order_reported"):
            ctx.report(
                f"the order of part {PART} from supplier {supplier} at {price} "
                "may or may not have been placed, and too long has passed to retry safely; "
                "please check with the supplier"
            )
            store.put("order_reported", True)
        return

    try:
        ctx.call("order", supplier, PART, price, key=key)
    except ctx.Unknown:
        # Same key: the supplier does it at most once.
        try:
            ctx.call("order", supplier, PART, price, key=key)
        except ctx.Unknown:
            raise  # crash and start again; the next run retries with the same key
    store.put("order", {"done": True, "supplier": supplier, "price": price})


def email_once(ctx, text):
    """Email can't recognise a repeat: mark it before sending, and after a crash
    between the two, report it rather than send again."""
    store = ctx.store
    state = store.get("email")
    if state is None:
        store.put("email", "sending")
        try:
            ctx.call("email", text)
            store.put("email", "sent")
        except ctx.Unknown:
            store.put("email", "unknown")
            ctx.report("the email to purchasing that no quote came for part 77 may not have gone")
    elif state == "sending":
        store.put("email", "unknown")
        ctx.report("the email to purchasing that no quote came for part 77 may not have gone")
