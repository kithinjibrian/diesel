"""Buy part 77 from the supplier with the lowest quote that arrived within an hour.

Store layout (everything survives a crash):
  started_at        when we started asking (the hour is counted from here)
  quote-{s}         {"price": p, "at": t} once supplier s answered within the hour
  decision          {"supplier": s, "price": p} or {"supplier": None} once the hour is over
  ordered           True once the order is placed
  email             "sending" | "sent" | "unknown" for the no-quote email
"""

PART = 77
SUPPLIERS = [1, 2, 3]
WINDOW = 3_600      # quotes count only if they arrive within one hour of starting
POLL = 60           # how often to ask again for quotes not yet in


def poll_quotes(ctx, started_at):
    """Ask every supplier that hasn't answered yet; save answers seen within the hour."""
    for s in SUPPLIERS:
        if ctx.store.get(f"quote-{s}") is not None:
            continue
        try:
            # Asking for a quote changes nothing that matters (no money moves), so it is
            # safe to ask again on every poll and after every restart.
            price = ctx.call("quote", s, PART)
        except ctx.Unknown:
            continue    # no reply this time: ask again on the next poll
        now = ctx.now()
        # We only know when we *saw* the answer, not when the supplier sent it. After a
        # crash and a long outage, an answer may first be seen after the hour even though
        # it arrived inside it; we can't tell, so we count only answers seen in time.
        if price is not None and now - started_at <= WINDOW:
            ctx.store.put(f"quote-{s}", {"price": price, "at": now})


def decide(ctx):
    """Lowest quote that arrived in time, or None if none did."""
    best = None
    for s in SUPPLIERS:
        q = ctx.store.get(f"quote-{s}")
        if q is None:
            continue
        if best is None or q["price"] < best["price"]:
            best = {"supplier": s, "price": q["price"]}
    return best if best is not None else {"supplier": None}


def place_order(ctx, decision):
    if ctx.store.get("ordered"):
        return
    s, price = decision["supplier"], decision["price"]
    # One order for part 77 from this run, whoever it goes to: the key names that action.
    # The decision is saved before ordering, so a retry always sends the same arguments.
    key = f"order-part-{PART}"
    try:
        ctx.call("order", s, PART, price, key=key)
    except ctx.Unknown:
        try:
            ctx.call("order", s, PART, price, key=key)  # same key: placed at most once
        except ctx.Unknown:
            # Let the program crash and start again; the retry uses the same key.
            # (If the supplier only remembers request ids for a while, a retry after a
            # long outage could order twice; the task doesn't say it forgets them.)
            raise
    ctx.store.put("ordered", True)


def email_no_quote(ctx):
    text = f"No supplier quoted a price for part {PART} within an hour; nothing was ordered."
    state = ctx.store.get("email")
    if state is None:
        # Email can't recognise a repeat: mark it as being sent first, so a crash
        # mid-send is reported instead of sending it twice.
        ctx.store.put("email", "sending")
        try:
            ctx.call("email", text)
            ctx.store.put("email", "sent")
        except ctx.Unknown:
            ctx.store.put("email", "unknown")
            ctx.report(f"the 'no quote for part {PART}' email to purchasing may not have gone")
    elif state != "sent":
        ctx.report(f"the 'no quote for part {PART}' email to purchasing may not have gone")


def main(ctx):
    decision = ctx.store.get("decision")

    if decision is None:
        started_at = ctx.store.get("started_at")
        if started_at is None:
            started_at = ctx.now()
            ctx.store.put("started_at", started_at)   # saved first: a restart keeps the clock

        while ctx.now() - started_at <= WINDOW:
            poll_quotes(ctx, started_at)
            if all(ctx.store.get(f"quote-{s}") is not None for s in SUPPLIERS):
                break   # everyone answered: no need to wait out the hour
            ctx.sleep(POLL)

        # The hour is over (or every supplier answered): decide once and keep the decision,
        # so a restart can't pick a different supplier.
        decision = decide(ctx)
        ctx.store.put("decision", decision)

    if decision["supplier"] is None:
        email_no_quote(ctx)
    else:
        place_order(ctx, decision)
