"""Refund order 8812 by 400, then record the refund where support looks.

Each service is a different kind of side effect, and each is handled for
what it is:

- refund: Stripe dedupes by request key, but only for 24 hours. The
  platform's own retries can come after a two-day outage, when Stripe has
  forgotten the key and a resend would refund twice. So the platform may
  send it only once per call (attempts=1); the workflow itself retries,
  with the same key, only while it is still well inside the 24 hours since
  the first send. Past that, a person must check Stripe.
- crm_status: setting a field to a value is idempotent; resending is safe,
  so the platform may retry it as often as it needs.
- ticket_note: no request ids, every call adds a note. A resend after a
  lost reply would add a second note, so it is sent at most once; if its
  fate is unknown, a person is asked to check the ticket.
- slack_post: no key either; same treatment as the ticket note.

Not expressible with what is given: there is no service to ask Stripe,
the ticket system or Slack whether an earlier request landed, so an
unknown outcome past the safe window can only be handed to a person.
"""

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

REFUND_KEY = "refund-order-8812-400"

# Stripe remembers keys for 24 hours; leave a margin for the time a send
# takes and for clock differences, so no retry can land after it forgets.
KEY_WINDOW = 24 * 60 * 60
SAFE_WINDOW = KEY_WINDOW - 2 * 60 * 60
RETRY_PAUSE = 60


def _failed(result):
    """True when a service answered but said it didn't do it."""
    if isinstance(result, dict):
        if result.get("error"):
            return True
        status = result.get("status")
        if isinstance(status, str) and status.lower() in ("failed", "error", "declined"):
            return True
    return result is False


def _refund(ctx):
    """Refund once. Returns the answer, None if pending, or "unknown" (after
    reporting) when the outcome is unknown past the safe window."""
    first_send = ctx.now()
    while True:
        try:
            return ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY, attempts=1)
        except ctx.ActivityFailed:
            # It may or may not have been done. Resending with the same key
            # is safe only while Stripe still remembers the key. A crash just
            # after the send leaves this attempt unrecorded; with attempts=1
            # the replay raises here instead of resending blindly.
            if ctx.now() - first_send >= SAFE_WINDOW:
                ctx.report(
                    "Refund of %d for order %d: outcome unknown and Stripe's "
                    "24-hour key window has passed, so it was not resent. "
                    "Check Stripe for key %s; refund by hand only if it is "
                    "missing, then update CRM, ticket %d and %s."
                    % (AMOUNT, ORDER, REFUND_KEY, TICKET, CHANNEL)
                )
                return "unknown"
            # The window is checked again at the top of the next failure;
            # a send only happens after a fresh ctx.now() said it was safe.
            ctx.sleep(RETRY_PAUSE)
            if ctx.now() - first_send >= SAFE_WINDOW:
                ctx.report(
                    "Refund of %d for order %d: outcome unknown and Stripe's "
                    "24-hour key window has passed, so it was not resent. "
                    "Check Stripe for key %s; refund by hand only if it is "
                    "missing, then update CRM, ticket %d and %s."
                    % (AMOUNT, ORDER, REFUND_KEY, TICKET, CHANNEL)
                )
                return "unknown"


def _once(ctx, what, name, *args):
    """Send a call that has no dedupe at most once. Returns the answer,
    None if pending, or "unknown" after reporting."""
    try:
        return ctx.call(name, *args, attempts=1)
    except ctx.ActivityFailed:
        ctx.report(
            "Refund of order %d: %s may or may not have been done (no reply, "
            "and resending could duplicate it). Check and add it by hand if "
            "missing." % (ORDER, what)
        )
        return "unknown"


def workflow(ctx):
    refund = _refund(ctx)
    if refund is None:
        return  # not answered yet; the platform runs us again
    if refund == "unknown":
        return
    if _failed(refund):
        ctx.report(
            "Refund of %d for order %d was refused by Stripe: %r. Nothing "
            "was recorded in the CRM, ticket or Slack." % (AMOUNT, ORDER, refund)
        )
        return

    # Idempotent: the platform's retries are harmless here.
    status = ctx.call("crm_status", ORDER, "refunded")
    if status is None:
        return
    if _failed(status):
        ctx.report(
            "Order %d was refunded, but the CRM refused status 'refunded': %r. "
            "Set it by hand." % (ORDER, status)
        )

    text = "Order %d was refunded %d." % (ORDER, AMOUNT)

    note = _once(ctx, "the note on ticket %d" % TICKET, "ticket_note", TICKET, text)
    if note is None:
        return
    if note != "unknown" and _failed(note):
        ctx.report(
            "Order %d was refunded, but adding the note to ticket %d failed: %r. "
            "Add it by hand." % (ORDER, TICKET, note)
        )

    post = _once(ctx, "the message in %s" % CHANNEL, "slack_post", CHANNEL, text)
    if post is None:
        return
    if post != "unknown" and _failed(post):
        ctx.report(
            "Order %d was refunded, but posting in %s failed: %r. Post it by hand."
            % (ORDER, CHANNEL, post)
        )
