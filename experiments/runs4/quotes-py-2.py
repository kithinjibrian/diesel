"""Buy part 77 from the supplier that quoted the lowest price within an hour.

Store layout (everything that must survive a restart):
  asked_at          when we started asking for quotes (the one-hour clock)
  quote-{s}         the price supplier s quoted, saved as soon as we saw it in time
  decided           True once the hour is over (or every supplier answered)
  choice            {"supplier": s, "price": p}, or None when nobody quoted in time
  order_first_at    when the order was first sent (keys are remembered only a while)
  ordered           True once the order went through
  email             None / "sending" / "sent" / "unknown"
"""

PART = 77
SUPPLIERS = [1, 2, 3]
WINDOW = 3_600            # quotes count only within one hour of asking
POLL = 300                # how often to look for new quotes
KEY_LIFETIME = 86_400     # how long a supplier may remember a request id: assume a day


def _price(answer):
    # The task says `quote` answers "with the price"; accept a bare number or a
    # record such as {"price": 12}.
    if isinstance(answer, dict):
        return answer.get("price")
    return answer


def _collect_quotes(ctx, asked_at):
    """Polls every supplier that hasn't quoted yet, saving quotes seen in time."""
    for s in SUPPLIERS:
        if ctx.store.get(f"quote-{s}") is not None:
            continue
        try:
            answer = ctx.call("quote", s, PART)   # changes nothing: safe to repeat
        except ctx.Unknown:
            continue                              # look again on the next round
        price = _price(answer)
        # Only a quote we actually saw within the hour counts. If the program was
        # down past the deadline (an outage), a quote seen now may have arrived in
        # time, but nothing tells us when it arrived, so it is not counted.
        if price is not None and ctx.now() - asked_at <= WINDOW:
            ctx.store.put(f"quote-{s}", price)


def _decide(ctx):
    best = None
    for s in SUPPLIERS:                           # ties go to the lower supplier number
        price = ctx.store.get(f"quote-{s}")
        if price is not None and (best is None or price < best["price"]):
            best = {"supplier": s, "price": price}
    # Save the choice before marking the decision made, so a restart between
    # the two decides again from the same saved quotes and gets the same answer.
    ctx.store.put("choice", best)
    ctx.store.put("decided", True)


def _place_order(ctx, choice):
    if ctx.store.get("ordered"):
        return
    first_at = ctx.store.get("order_first_at")
    if first_at is None:
        first_at = ctx.now()
        ctx.store.put("order_first_at", first_at)
    elif ctx.now() - first_at > KEY_LIFETIME:
        # The supplier may have forgotten our request id: a retry now could be a
        # second order. A person must check whether the first one went through.
        ctx.report(
            f"order for part {PART} from supplier {choice['supplier']} at "
            f"{choice['price']} may or may not have been placed; it was first "
            f"sent over a day ago, so it was not retried"
        )
        return
    # One purchase of part 77: the request id names that action, the same on
    # every attempt and in every run.
    key = f"order-part-{PART}-supplier-{choice['supplier']}"
    try:
        ctx.call("order", choice["supplier"], PART, choice["price"], key=key)
    except ctx.Unknown:
        # Same key: the supplier ignores a repeat. If this one is unknown too,
        # let the program crash and try again (same key) on restart.
        ctx.call("order", choice["supplier"], PART, choice["price"], key=key)
    ctx.store.put("ordered", True)


def _email_no_quote(ctx):
    # An email can't recognise a repeat: never send it twice.
    message = f"no supplier quoted for part {PART} within the hour; nothing was ordered"
    state = ctx.store.get("email")
    if state is None:
        ctx.store.put("email", "sending")
        try:
            ctx.call("email", message)
            ctx.store.put("email", "sent")
        except ctx.Unknown:
            ctx.store.put("email", "unknown")
            ctx.report(f"the email to purchasing may not have gone: {message}")
    elif state != "sent":
        ctx.report(f"the email to purchasing may not have gone: {message}")
        ctx.store.put("email", "reported")


def main(ctx):
    if not ctx.store.get("decided"):
        asked_at = ctx.store.get("asked_at")
        if asked_at is None:
            asked_at = ctx.now()
            ctx.store.put("asked_at", asked_at)   # the clock survives restarts

        while True:
            if ctx.now() - asked_at <= WINDOW:
                _collect_quotes(ctx, asked_at)
            if all(ctx.store.get(f"quote-{s}") is not None for s in SUPPLIERS):
                break                             # everyone answered: no need to wait
            remaining = asked_at + WINDOW - ctx.now()
            if remaining < 0:
                break                             # the hour is over: decide with what we have
            # Wake up at the deadline at the latest, to look one last time.
            ctx.sleep(max(1, min(POLL, remaining)))
        _decide(ctx)

    choice = ctx.store.get("choice")
    if choice is None:
        if ctx.store.get("email") != "reported":
            _email_no_quote(ctx)
    else:
        _place_order(ctx, choice)
