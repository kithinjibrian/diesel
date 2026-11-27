ORDER = 8812
AMOUNT = 1500
DEADLINE = 2 * 86_400          # each team has 2 days from when it was asked
KEY_LIFETIME = 24 * 3_600      # Stripe remembers request keys for 24 hours
POLL = 600

APPROVED_TEXT = "Your refund of 1500 for order 8812 is on its way."
REVIEW_TEXT = "Your refund for order 8812 is under review."


def ask(ctx, team, service):
    """Put the request in a team's queue once; return when it was asked."""
    asked_at = ctx.store.get(f"{team}_asked_at")
    if asked_at is None:
        # A repeat only adds a duplicate request to a queue; pass a key in
        # case the service recognises it.
        while True:
            try:
                ctx.call(service, ORDER, key=f"{team}-approval-{ORDER}")
                break
            except ctx.Unknown:
                ctx.sleep(60)
        asked_at = ctx.now()
        ctx.store.put(f"{team}_asked_at", asked_at)
    return asked_at


def decision(ctx, team, service, asked_at):
    """The team's answer: True, False, or None if no answer came within 2 days.

    Saved once known, so a restart never changes it."""
    saved = ctx.store.get(f"{team}_decision", "none")
    if saved != "none":
        return saved
    try:
        answer = ctx.call(service, ORDER)
    except ctx.Unknown:
        answer = None
    if answer is not None:
        answer = bool(answer)
        ctx.store.put(f"{team}_decision", answer)
        return answer
    if ctx.now() - asked_at > DEADLINE:
        ctx.store.put(f"{team}_decision", None)
        return None
    return "waiting"


def do_refund(ctx):
    """Refund at most once. Returns True when done, False when a person must look."""
    state = ctx.store.get("refund")
    if state == "done":
        return True
    if state == "needs_person":
        return False
    started = ctx.store.get("refund_started_at")
    if started is None:
        started = ctx.now()
        ctx.store.put("refund_started_at", started)
    while True:
        # The same key on every attempt, but only while Stripe still remembers
        # it: after that a retry would be a second refund.
        if ctx.now() - started > KEY_LIFETIME:
            ctx.store.put("refund", "needs_person")
            ctx.report(f"the refund of {AMOUNT} on order {ORDER} may or may not "
                       "have gone through; check Stripe and email the customer")
            return False
        try:
            ctx.call("refund", ORDER, AMOUNT, key=f"refund-{ORDER}")
            ctx.store.put("refund", "done")
            return True
        except ctx.Unknown:
            ctx.sleep(60)


def send_email(ctx, text):
    """Email the customer exactly once; report if it may not have gone."""
    state = ctx.store.get("email")
    if state is None:
        ctx.store.put("email", "sending")
        try:
            ctx.call("email", ORDER, text)
            ctx.store.put("email", "sent")
        except ctx.Unknown:
            ctx.store.put("email", "unknown")
            ctx.report(f"the email to the customer of order {ORDER} may not have "
                       f"gone: {text!r}")
    elif state == "sending":
        ctx.store.put("email", "unknown")
        ctx.report(f"the email to the customer of order {ORDER} may not have "
                   f"gone: {text!r}")


def main(ctx):
    outcome = ctx.store.get("outcome")
    if outcome is None:
        finance_at = ask(ctx, "finance", "ask_finance")
        ops_at = ask(ctx, "ops", "ask_ops")
        while True:
            fin = decision(ctx, "finance", "finance_decision", finance_at)
            ops = decision(ctx, "ops", "ops_decision", ops_at)
            # One decline or a missed deadline settles it; no need to wait for
            # the other team.
            if fin in (False, None) or ops in (False, None):
                outcome = "review"
                break
            if fin is True and ops is True:
                outcome = "refund"
                break
            ctx.sleep(POLL)
        ctx.store.put("outcome", outcome)

    if outcome == "refund":
        if not do_refund(ctx):
            return  # a person settles the refund and the customer's email
        send_email(ctx, APPROVED_TEXT)
    else:
        send_email(ctx, REVIEW_TEXT)
