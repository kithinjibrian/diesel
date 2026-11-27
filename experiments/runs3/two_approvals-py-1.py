"""Refund 1500 on order 8812, only if finance and operations both approve,
each within 2 days of being asked. The customer gets exactly one email.

Every step keeps its progress in ctx.store so main(ctx) can be started
again from the top at any line.
"""

ORDER = 8812
AMOUNT = 1500
DEADLINE = 2 * 86_400          # each team has 2 days from being asked
STRIPE_KEY_LIFE = 24 * 3_600   # Stripe remembers request keys for 24 hours
POLL = 600

TEAMS = {
    "finance": ("ask_finance", "finance_decision"),
    "ops": ("ask_ops", "ops_decision"),
}


def ask(ctx, team):
    """Put the approval request in the team's queue, once; start its clock."""
    ask_service, _ = TEAMS[team]
    if ctx.store.get(f"asked-{team}") == "done":
        return
    # The clock starts before the first attempt and is never reset, so a
    # restart can't give a team more than its 2 days.
    if ctx.store.get(f"asked_at-{team}") is None:
        ctx.store.put(f"asked_at-{team}", ctx.now())
    # A repeated request only adds a duplicate to a queue, and the key lets
    # the queue drop it if it can; never asking would be worse.
    try:
        ctx.call(ask_service, ORDER, key=f"ask-{team}-{ORDER}")
    except ctx.Unknown:
        ctx.call(ask_service, ORDER, key=f"ask-{team}-{ORDER}")
    ctx.store.put(f"asked-{team}", "done")


def check(ctx, team):
    """Record the team's decision once known: True, False, or "timeout".

    Returns the recorded verdict, or None while still waiting.
    """
    verdict = ctx.store.get(f"verdict-{team}")
    if verdict is not None:
        return verdict
    _, decision_service = TEAMS[team]
    asked_at = ctx.store.get(f"asked_at-{team}")
    try:
        answer = ctx.call(decision_service, ORDER)
    except ctx.Unknown:
        answer = None
    late = ctx.now() - asked_at > DEADLINE
    if answer is not None and not late:
        ctx.store.put(f"verdict-{team}", bool(answer))
        return bool(answer)
    if late:
        # Seen only after the deadline (perhaps after an outage): we can't
        # show it came in time, so it doesn't count.
        ctx.store.put(f"verdict-{team}", "timeout")
        if answer:
            ctx.report(
                f"{team} approved the refund on order {ORDER}, but it was "
                f"first seen after the 2-day deadline; the refund was not "
                f"made and the customer was told it is under review"
            )
        return "timeout"
    return None


def decide(ctx):
    """Wait for both teams; return "refund" or "review"."""
    outcome = ctx.store.get("outcome")
    if outcome is not None:
        return outcome
    for team in TEAMS:
        ask(ctx, team)
    while True:
        verdicts = [check(ctx, team) for team in TEAMS]
        if any(v is False or v == "timeout" for v in verdicts):
            outcome = "review"
            break
        if all(v is True for v in verdicts):
            outcome = "refund"
            break
        ctx.sleep(POLL)
    ctx.store.put("outcome", outcome)
    return outcome


def do_refund(ctx):
    """Refund once through Stripe. Returns True when it is known done."""
    state = ctx.store.get("refund")
    if state == "done":
        return True
    started = ctx.store.get("refund_started_at")
    if started is None:
        started = ctx.now()
        ctx.store.put("refund_started_at", started)
    key = f"refund-{ORDER}"
    for _ in range(3):
        # Past Stripe's 24-hour key memory a retry would be a new refund.
        if ctx.now() - started > STRIPE_KEY_LIFE:
            ctx.store.put("refund", "unknown")
            ctx.report(
                f"the refund of {AMOUNT} on order {ORDER} may or may not "
                f"have gone through, and it is too late to retry it safely; "
                f"check Stripe, then email the customer"
            )
            return False
        try:
            ctx.call("refund", ORDER, AMOUNT, key=key)
            ctx.store.put("refund", "done")
            return True
        except ctx.Unknown:
            ctx.sleep(60)
    ctx.store.put("refund", "unknown")
    ctx.report(
        f"the refund of {AMOUNT} on order {ORDER} got no reply after "
        f"several tries; check Stripe, then email the customer"
    )
    return False


def send_email(ctx, text):
    """Email the customer at most once; report if it may not have gone."""
    state = ctx.store.get("email")
    if state is None:
        ctx.store.put("email", "sending")
        try:
            ctx.call("email", ORDER, text)
            ctx.store.put("email", "sent")
        except ctx.Unknown:
            ctx.store.put("email", "unknown")
            ctx.report(f"the email to the customer of order {ORDER} may not have gone: {text!r}")
    elif state != "sent":
        ctx.report(f"the email to the customer of order {ORDER} may not have gone")


def main(ctx):
    if ctx.store.get("refund") == "unknown" and ctx.store.get("email") is None:
        # A person was told to sort the refund out; don't guess.
        ctx.report(f"the refund on order {ORDER} is unresolved; no email sent")
        return
    outcome = decide(ctx)
    if outcome == "refund":
        if do_refund(ctx):
            send_email(ctx, "Your refund is on its way.")
    else:
        send_email(ctx, "Your refund is under review.")
