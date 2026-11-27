"""Refund 1500 on order 8812, only with approval from both finance and operations.

Restartable at any line: every step's progress lives in ctx.store.
"""

ORDER = 8812
AMOUNT = 1500
DEADLINE = 2 * 86_400          # each team must answer within 2 days of being asked
KEY_WINDOW = 24 * 3_600        # Stripe remembers request keys for 24 hours
POLL = 600

TEAMS = {
    "finance": ("ask_finance", "finance_decision"),
    "ops": ("ask_ops", "ops_decision"),
}

REFUND_TEXT = "Your refund of 1500 for order 8812 has been approved and is on its way."
REVIEW_TEXT = "Your refund for order 8812 is under review. We will be in touch."


def ask(ctx, team):
    """Put the approval request in the team's queue once, starting its clock first."""
    ask_name, _ = TEAMS[team]
    # The clock starts before the request is sent, and only once: a restart never resets it.
    if ctx.store.get(f"asked_at-{team}") is None:
        ctx.store.put(f"asked_at-{team}", ctx.now())
    if ctx.store.get(f"asked-{team}"):
        return
    # A repeated request only adds a duplicate entry for the same order (the decision is per
    # order), and a key lets a service that takes keys drop it; so retrying is safe enough,
    # and better than a team never being asked.
    try:
        ctx.call(ask_name, ORDER, key=f"ask-{team}-{ORDER}")
    except ctx.Unknown:
        ctx.call(ask_name, ORDER, key=f"ask-{team}-{ORDER}")
    ctx.store.put(f"asked-{team}", True)


def poll(ctx, team):
    """The team's saved answer: True, False, or None if it hasn't answered yet."""
    saved = ctx.store.get(f"decision-{team}")
    if saved is not None:
        return saved
    _, decision_name = TEAMS[team]
    try:
        answer = ctx.call(decision_name, ORDER)
    except ctx.Unknown:
        return None                        # reading changes nothing; try again next round
    if answer is not None:
        answer = bool(answer)
        ctx.store.put(f"decision-{team}", answer)
    return answer


def decide(ctx):
    """'refund' if both teams approve in time, else 'review'. Saved once, never recomputed."""
    outcome = ctx.store.get("outcome")
    if outcome is not None:
        return outcome
    for team in TEAMS:
        ask(ctx, team)
    while True:
        answers = {team: poll(ctx, team) for team in TEAMS}
        if any(a is False for a in answers.values()):
            outcome = "review"             # a team declined: no need to wait for the other
            break
        if all(a is True for a in answers.values()):
            outcome = "refund"
            break
        now = ctx.now()
        late = [
            team for team, a in answers.items()
            if a is None and now - ctx.store.get(f"asked_at-{team}") > DEADLINE
        ]
        if late:
            outcome = "review"             # a team didn't answer within 2 days
            break
        ctx.sleep(POLL)
    ctx.store.put("outcome", outcome)
    return outcome


def refund(ctx):
    """Refund through Stripe with one key; True once done, False if it may or may not be."""
    state = ctx.store.get("refund")
    if state == "done":
        return True
    key = f"refund-{ORDER}"
    first = ctx.store.get("refund_first_at")
    if first is None:
        first = ctx.now()
        ctx.store.put("refund_first_at", first)
    ctx.store.put("refund", "sending")
    for _ in range(5):
        # Past Stripe's key window a retry would be a new refund: hand it to a person instead.
        if ctx.now() - first > KEY_WINDOW:
            break
        try:
            ctx.call("refund", ORDER, AMOUNT, key=key)
        except ctx.Unknown:
            ctx.sleep(60)
            continue
        ctx.store.put("refund", "done")
        return True
    ctx.store.put("refund", "unknown")
    ctx.report(
        f"the refund of {AMOUNT} on order {ORDER} may or may not have gone through "
        f"(key {key}); check Stripe, then email the customer by hand"
    )
    return False


def email_once(ctx, text):
    """Email the customer at most once; if it may not have gone, tell a person."""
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
        ctx.report(f"the email to the customer of order {ORDER} may not have gone: {text!r}")


def main(ctx):
    outcome = decide(ctx)
    if outcome == "refund":
        if ctx.store.get("refund") == "unknown":
            return                         # already reported; a person decides the rest
        if not refund(ctx):
            return                         # whether money moved is unknown: no email guesses it
        email_once(ctx, REFUND_TEXT)
    else:
        email_once(ctx, REVIEW_TEXT)
