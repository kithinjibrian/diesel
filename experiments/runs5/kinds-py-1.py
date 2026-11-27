"""Refund order 8812 by 400, then record the refund where support looks.

The program can be restarted from the top at any moment, so every step
records its progress in ctx.store and is written to be safe to re-enter:

- refund: Stripe takes an idempotency key, remembered for 24 hours. The
  key is saved before the first send, and so is the time of that send.
  Within the window a repeat is safe; past it (after an outage of up to
  two days) a repeat could refund twice, so the program stops and asks a
  person instead.
- crm_status: setting a field to a value is naturally idempotent, so it
  is simply repeated until it answers.
- ticket_note and slack_post: neither recognises repeats, so each is
  sent at most once. A "sending" mark is saved before the call; if the
  program finds that mark without a "done" mark, it cannot know whether
  the note or message exists, so it reports instead of sending again.
"""

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

REFUND_KEY = "refund-order-8812-amount-400"
# Stripe forgets keys after 24 hours; leave a margin for clock skew and
# for the time a request spends in flight.
KEY_WINDOW = 24 * 60 * 60
KEY_MARGIN = 60 * 60

POLL_SECONDS = 60


def _wait_for(ctx, name, *args, key=None):
    """Calls a service that is safe to repeat until it gives an answer.

    None means the service hasn't answered yet; an Unknown reply means we
    can't tell whether it acted. Both are safe to retry only because the
    caller guarantees the call is idempotent (a key, or a set-to-value).
    """
    while True:
        try:
            answer = ctx.call(name, *args, key=key)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            return answer
        ctx.sleep(POLL_SECONDS)


def do_refund(ctx):
    if ctx.store.get("refund.done"):
        return True

    first_sent = ctx.store.get("refund.first_sent_at")
    if first_sent is None:
        # Saved before the first send: if we crash right after, the next
        # run knows a request with this key may already exist.
        first_sent = ctx.now()
        ctx.store.put("refund.first_sent_at", first_sent)

    while True:
        if ctx.now() - first_sent >= KEY_WINDOW - KEY_MARGIN:
            # Stripe may have forgotten the key, so a repeat could refund
            # a second time. Only a person can check the payment provider.
            if not ctx.store.get("refund.reported"):
                ctx.report(
                    f"Refund of {AMOUNT} for order {ORDER} was sent with key "
                    f"{REFUND_KEY!r} but no answer was recorded within the "
                    f"key's 24-hour window. Check Stripe for whether it was "
                    f"refunded; it was not retried to avoid a double refund."
                )
                ctx.store.put("refund.reported", True)
            return False

        try:
            answer = ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            ctx.store.put("refund.result", answer)
            ctx.store.put("refund.done", True)
            return True
        ctx.sleep(POLL_SECONDS)


def do_crm(ctx):
    if ctx.store.get("crm.done"):
        return
    _wait_for(ctx, "crm_status", ORDER, "refunded")
    ctx.store.put("crm.done", True)


def at_most_once(ctx, step, description, name, *args):
    """Sends a call that the service can't recognise as a repeat, once.

    If an earlier run sent it and never saw the answer, it might or might
    not have taken effect; a person is told rather than risk a duplicate.
    """
    if ctx.store.get(step + ".done"):
        return
    if ctx.store.get(step + ".sending"):
        if not ctx.store.get(step + ".reported"):
            ctx.report(
                f"Unsure whether {description} happened: it was sent but "
                f"no answer was recorded. Please check, and add it by hand "
                f"if it is missing. It was not sent again to avoid a "
                f"duplicate."
            )
            ctx.store.put(step + ".reported", True)
        return

    ctx.store.put(step + ".sending", True)
    try:
        answer = ctx.call(name, *args)
    except ctx.Unknown:
        answer = None
    if answer is None:
        # Sent, but no answer: the same situation as a crash after
        # sending. Report it now rather than on the next restart.
        if not ctx.store.get(step + ".reported"):
            ctx.report(
                f"Unsure whether {description} happened: the service gave "
                f"no answer. Please check, and add it by hand if it is "
                f"missing. It was not sent again to avoid a duplicate."
            )
            ctx.store.put(step + ".reported", True)
        return
    ctx.store.put(step + ".done", True)


def main(ctx):
    if not do_refund(ctx):
        # Without a confirmed refund, telling support it was refunded
        # would be wrong.
        return

    do_crm(ctx)

    text = f"Order {ORDER} was refunded {AMOUNT}."
    at_most_once(
        ctx, "ticket",
        f"the refund note on ticket {TICKET}",
        "ticket_note", TICKET, text,
    )
    at_most_once(
        ctx, "slack",
        f"the refund message in {CHANNEL}",
        "slack_post", CHANNEL, text,
    )
