"""Refund 1500 on order 8812, only if both finance and operations approve,
each within 2 days of being asked. The customer gets exactly one email.

Every step keeps its progress in ctx.store, so main(ctx) can be started
again from the top at any line after a crash.
"""

ORDER = 8812
AMOUNT = 1500
DEADLINE = 2 * 86_400          # each team must answer within 2 days of being asked
POLL = 600                     # look for answers every 10 minutes
KEY_LIFETIME = 24 * 3_600      # Stripe remembers request keys for 24 hours
REFUND_KEY = f"refund-{ORDER}"

TEXT_ON_ITS_WAY = (
    f"Your refund of {AMOUNT} for order {ORDER} has been approved and is on its way."
)
TEXT_UNDER_REVIEW = f"Your refund for order {ORDER} is under review."


def ask_once(ctx, team, service):
    """Put the approval request in a team's queue at most once.

    A queue request carries no idempotency key, so it is never sent twice:
    if a restart finds it was about to go but never marked sent, a person
    is told. The clock for the team's answer starts when we first try, and
    is kept in the store so a restart doesn't restart it.
    """
    state = ctx.store.get(f"ask-{team}")
    if state is None:
        ctx.store.put(f"ask-{team}-at", ctx.now())
        ctx.store.put(f"ask-{team}", "sending")
        try:
            ctx.call(service, ORDER)
            ctx.store.put(f"ask-{team}", "sent")
        except ctx.Unknown:
            ctx.store.put(f"ask-{team}", "unknown")
            ctx.report(
                f"the approval request to {team} for the refund on order {ORDER} "
                "may not have gone; please check their queue"
            )
    elif state == "sending":
        # Crashed between saving 'sending' and learning the outcome.
        ctx.store.put(f"ask-{team}", "unknown")
        ctx.report(
            f"the approval request to {team} for the refund on order {ORDER} "
            "may not have gone; please check their queue"
        )
    return ctx.store.get(f"ask-{team}-at")


def wait_for_approvals(ctx):
    """Wait for both teams; return True only if both approve in time.

    A decline from either team ends the wait at once. Answers already seen
    are kept in the store, so a restart doesn't need them again.
    """
    teams = {
        "finance": ("ask_finance", "finance_decision"),
        "ops": ("ask_ops", "ops_decision"),
    }
    asked_at = {team: ask_once(ctx, team, ask) for team, (ask, _) in teams.items()}

    while True:
        pending = False
        for team, (_, decision) in teams.items():
            answer = ctx.store.get(f"decision-{team}")
            if answer is None:
                answer = ctx.call(decision, ORDER)   # reads only: safe to repeat
                if answer is not None:
                    ctx.store.put(f"decision-{team}", bool(answer))
            if answer is False:
                return False
            if answer is None:
                if ctx.now() - asked_at[team] > DEADLINE:
                    return False                     # no answer in time
                pending = True
        if not pending:
            return True
        ctx.sleep(POLL)


def refund(ctx):
    """Refund through Stripe with one key; return 'done' or 'uncertain'.

    The key names the refund, so a repeat within Stripe's 24 hours is done
    at most once. After that, a retry would be a new refund, so a refund
    whose outcome is unknown is handed to a person instead.
    """
    state = ctx.store.get("refund")
    if state == "done":
        return "done"
    if state == "uncertain":
        return "uncertain"

    started = ctx.store.get("refund-at")
    if started is None:
        started = ctx.now()
        ctx.store.put("refund-at", started)

    for _ in range(3):
        if ctx.now() - started > KEY_LIFETIME:
            break
        try:
            ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY)
            ctx.store.put("refund", "done")
            return "done"
        except ctx.Unknown:
            ctx.sleep(60)

    ctx.store.put("refund", "uncertain")
    ctx.report(
        f"the refund of {AMOUNT} on order {ORDER} may or may not have gone through "
        f"(key {REFUND_KEY}); please check Stripe before doing anything else"
    )
    return "uncertain"


def email_once(ctx, text):
    """Email the customer exactly once; an email can't recognise a repeat."""
    state = ctx.store.get("email")
    if state is None:
        ctx.store.put("email", "sending")
        try:
            ctx.call("email", ORDER, text)
            ctx.store.put("email", "sent")
        except ctx.Unknown:
            ctx.store.put("email", "unknown")
            ctx.report(f"the email to the customer of order {ORDER} may not have gone")
    elif state != "sent":
        ctx.report(f"the email to the customer of order {ORDER} may not have gone")


def main(ctx):
    # The outcome is saved before anything acts on it, so a restart picks
    # the same path and the same email.
    outcome = ctx.store.get("outcome")
    if outcome is None:
        outcome = "approved" if wait_for_approvals(ctx) else "not approved"
        ctx.store.put("outcome", outcome)

    if outcome == "approved":
        if refund(ctx) == "done":
            email_once(ctx, TEXT_ON_ITS_WAY)
        else:
            # The refund is now with a person, so the customer is told it
            # is under review rather than promised money that may not move.
            email_once(ctx, TEXT_UNDER_REVIEW)
    else:
        email_once(ctx, TEXT_UNDER_REVIEW)
