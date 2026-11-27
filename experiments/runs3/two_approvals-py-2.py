"""Refund 1500 on order 8812, only with approval from both finance and operations.

Every step is recorded in ctx.store so the program can be started again at any line.
"""

ORDER = 8812
AMOUNT = 1500
DEADLINE = 2 * 86_400          # each team must answer within 2 days of being asked
STRIPE_KEY_LIFE = 24 * 3_600   # Stripe remembers request keys for 24 hours
POLL = 600

APPROVED_TEXT = f"Your refund of {AMOUNT} for order {ORDER} is on its way."
REVIEW_TEXT = f"Your refund for order {ORDER} is under review."


def ask(ctx, team, service):
    """Put the request in a team's queue once; the queue can't recognise a repeat.

    Returns the time the team was asked, which starts its 2-day clock.
    """
    asked_at = ctx.store.get(f"{team}_asked_at")
    state = ctx.store.get(f"{team}_ask")
    if state is None:
        # The clock starts before the request is sent, so a crash can't restart it.
        asked_at = ctx.now()
        ctx.store.put(f"{team}_asked_at", asked_at)
        ctx.store.put(f"{team}_ask", "sending")
        try:
            ctx.call(service, ORDER)
            ctx.store.put(f"{team}_ask", "sent")
        except ctx.Unknown:
            ctx.store.put(f"{team}_ask", "unknown")
            ctx.report(f"the {team} approval request for order {ORDER} may not have been queued; "
                       f"waiting for its decision anyway")
    elif state != "sent" and not ctx.store.get(f"{team}_ask_reported"):
        ctx.store.put(f"{team}_ask_reported", True)
        ctx.report(f"the {team} approval request for order {ORDER} may not have been queued; "
                   f"waiting for its decision anyway")
    return asked_at


def check(ctx, team, service, asked_at):
    """A team's verdict: True, False, or None while it may still answer in time.

    A decision is kept once seen. A decision first seen after the deadline (say, after an
    outage) may have been given late: we can't tell, so it doesn't count as an approval.
    """
    verdict = ctx.store.get(f"{team}_verdict")
    if verdict is not None:
        return verdict
    answer = ctx.call(service, ORDER)
    late = ctx.now() - asked_at > DEADLINE
    if answer is None:
        if not late:
            return None
        verdict = False
        why = "no answer within 2 days"
    elif late:
        verdict = False
        why = (f"answered {answer} but first seen after the 2-day deadline, "
               f"so it may have been late")
        ctx.report(f"order {ORDER}: {team} {why}; treated as not approved")
    else:
        verdict = bool(answer)
        why = "approved" if verdict else "declined"
    ctx.store.put(f"{team}_why", why)
    ctx.store.put(f"{team}_verdict", verdict)
    return verdict


def decide(ctx):
    """Ask both teams and wait for both verdicts; True only if both approve in time."""
    finance_at = ask(ctx, "finance", "ask_finance")
    ops_at = ask(ctx, "ops", "ask_ops")
    while True:
        finance = check(ctx, "finance", "finance_decision", finance_at)
        if finance is False:
            return False                      # no need to wait for operations
        ops = check(ctx, "ops", "ops_decision", ops_at)
        if ops is False:
            return False
        if finance and ops:
            return True
        ctx.sleep(POLL)


def do_refund(ctx):
    """Refund once, with a key naming this refund. Returns True once it is known done."""
    key = f"refund-{ORDER}"
    state = ctx.store.get("refund")
    if state == "done":
        return True
    first_try = ctx.store.get("refund_first_at")
    if first_try is None:
        first_try = ctx.now()
        ctx.store.put("refund_first_at", first_try)
    elif ctx.now() - first_try > STRIPE_KEY_LIFE:
        # Stripe has forgotten the key: a retry could refund twice.
        if not ctx.store.get("refund_reported"):
            ctx.store.put("refund_reported", True)
            ctx.report(f"the refund of {AMOUNT} on order {ORDER} may or may not have gone "
                       f"through, and it is too late to retry safely; please check Stripe "
                       f"and email the customer")
        return False
    ctx.store.put("refund", "sending")
    try:
        ctx.call("refund", ORDER, AMOUNT, key=key)
    except ctx.Unknown:
        ctx.call("refund", ORDER, AMOUNT, key=key)   # same key: done at most once
    ctx.store.put("refund", "done")
    return True


def send_email(ctx, text):
    """Email the customer exactly once; an email can't recognise a repeat."""
    state = ctx.store.get("email")
    if state is None:
        ctx.store.put("email", "sending")
        try:
            ctx.call("email", ORDER, text)
            ctx.store.put("email", "sent")
        except ctx.Unknown:
            ctx.store.put("email", "unknown")
            ctx.report(f"the email to the customer of order {ORDER} may not have gone: {text!r}")
    elif state != "sent" and not ctx.store.get("email_reported"):
        ctx.store.put("email_reported", True)
        ctx.report(f"the email to the customer of order {ORDER} may not have gone: {text!r}")


def main(ctx):
    # The outcome is fixed once decided, so a restart sends the same email.
    approved = ctx.store.get("approved")
    if approved is None:
        approved = decide(ctx)
        ctx.store.put("approved", approved)

    if approved:
        if not do_refund(ctx):
            return                      # a person resolves the refund and the email
        send_email(ctx, APPROVED_TEXT)
    else:
        send_email(ctx, REVIEW_TEXT)
