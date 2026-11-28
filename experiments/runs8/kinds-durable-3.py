"""Refund order 8812 by 400, then record the refund everywhere support looks.

Each service is treated by what it does with a repeat:

- refund: Stripe takes an idempotency key, but only remembers it for 24 hours.
  A crash after the refund was sent but before its result was recorded,
  followed by a two-day outage, would make the platform resend it with a key
  Stripe has forgotten: a second refund of 400. The workflow cannot read a
  fresh clock between being restarted and the platform resending the call
  (every ctx.now() before the call was journaled in the first run), so it
  cannot tell an old retry from a fresh one. Not expressible with what ctx
  gives; the best we can do is send the refund at most once (attempts=1) and,
  if its outcome is unknown, ask a person to check Stripe rather than risk
  refunding twice. The key still protects any resend the platform makes.
  (This assumes attempts counts sends across restarts; the reference doesn't
  say otherwise.)
- crm_status: setting a field to the same value twice is harmless, so it is
  left to the platform's retries.
- ticket_note: no request ids; every call adds a note, so a resend leaves a
  duplicate note. Sent at most once; if lost, a person is told.
- slack_post: no key either; a resend is a duplicate message. Same treatment.
"""

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"


def workflow(ctx):
    try:
        refund = ctx.call("refund", ORDER, AMOUNT, key=f"refund-{ORDER}-{AMOUNT}", attempts=1)
    except ctx.ActivityFailed:
        ctx.report(
            f"The refund of {AMOUNT} for order {ORDER} may or may not have gone through "
            f"(no answer from Stripe). Check Stripe for key refund-{ORDER}-{AMOUNT} before "
            f"refunding again; nothing has been recorded in the CRM, ticket {TICKET} or {CHANNEL}."
        )
        return
    if refund is None:
        # The service hasn't answered yet: record nothing as refunded until it has.
        # The platform resumes the workflow from the journal when the answer comes.
        return

    # Idempotent: setting the same status again changes nothing.
    ctx.call("crm_status", ORDER, "refunded")

    text = f"Order {ORDER} was refunded {AMOUNT}."
    try:
        ctx.call("ticket_note", TICKET, text, attempts=1)
    except ctx.ActivityFailed:
        ctx.report(
            f"Could not confirm the note on ticket {TICKET} that order {ORDER} was refunded. "
            f"Check the ticket and add it if it is missing (it may already be there)."
        )

    try:
        ctx.call("slack_post", CHANNEL, text, attempts=1)
    except ctx.ActivityFailed:
        ctx.report(
            f"Could not confirm the {CHANNEL} message that order {ORDER} was refunded. "
            f"Check the channel and post it if it is missing (it may already be there)."
        )
