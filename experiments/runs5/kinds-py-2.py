"""Refund order 8812 by 400, then record the refund everywhere support looks.

The program can crash anywhere and is started again from the top, so every
step records in ctx.store what it is about to do before doing it, and what
it did once it is done. On a restart each step looks at those records:

- done: skip it.
- never started: do it.
- started but not known to be done: it depends on the service.
  * refund: Stripe remembers keys for 24 hours, so a retry with the same key
    is safe inside that window. After it (an outage can last two days) a
    retry could refund twice, so a person must check Stripe instead.
  * crm_status: setting a field to the same value twice is harmless, so it
    is simply retried.
  * ticket_note and slack_post: no request ids, so a retry may add a second
    note or message. The program does not guess: it reports to a person and
    leaves the step for them.
"""

ORDER = 8812
AMOUNT = 400
TICKET = 55
CHANNEL = "#refunds"

REFUND_KEY = "refund-order-8812-400"
# Stripe forgets keys after 24 hours; stop retrying well before that, since
# the time between our check and Stripe receiving the request is not zero.
KEY_SAFE_FOR = 23 * 60 * 60

RETRY_WAIT = 60
MAX_TRIES = 10

NOTE_TEXT = "Order 8812 was refunded 400."
SLACK_TEXT = "Order 8812 has been refunded 400."


class NeedsPerson(Exception):
    """A step that cannot be finished safely without a person looking."""


def main(ctx):
    try:
        do_refund(ctx)
    except NeedsPerson:
        # Nothing else may be recorded as refunded until the refund is known.
        return "waiting for a person: refund"

    do_crm(ctx)

    blocked = []
    for step in (note_step, slack_step):
        try:
            step(ctx)
        except NeedsPerson:
            blocked.append(step.__name__)

    if blocked:
        return "refunded; waiting for a person: " + ", ".join(blocked)
    return "done"


# The refund: keyed, so safe to retry while Stripe still remembers the key.

def do_refund(ctx):
    if ctx.store.get("refund.done"):
        return
    if ctx.store.get("refund.blocked"):
        raise NeedsPerson()

    started = ctx.store.get("refund.started_at")
    if started is None:
        started = ctx.now()
        ctx.store.put("refund.started_at", started)

    for _ in range(MAX_TRIES):
        if ctx.now() - started >= KEY_SAFE_FOR:
            block(ctx, "refund",
                  "The refund of 400 for order 8812 was sent at time %d but "
                  "no answer was recorded, and Stripe's idempotency key has "
                  "expired. Check in Stripe whether it was refunded; do not "
                  "refund again without checking." % started)
        try:
            answer = ctx.call("refund", ORDER, AMOUNT, key=REFUND_KEY)
        except ctx.Unknown:
            answer = None
        if answer is not None:
            ctx.store.put("refund.result", answer)
            ctx.store.put("refund.done", True)
            return
        ctx.sleep(RETRY_WAIT)

    block(ctx, "refund",
          "The refund of 400 for order 8812 got no answer after %d tries "
          "(key %s). Check in Stripe whether it was refunded."
          % (MAX_TRIES, REFUND_KEY))


# The CRM status: setting it twice is the same as setting it once.

def do_crm(ctx):
    if ctx.store.get("crm.done"):
        return
    while True:
        try:
            answer = ctx.call("crm_status", ORDER, "refunded")
        except ctx.Unknown:
            answer = None
        if answer is not None:
            ctx.store.put("crm.done", True)
            return
        ctx.sleep(RETRY_WAIT)


# The ticket note and the Slack post: a repeat adds a second one.

def note_step(ctx):
    at_most_once(ctx, "ticket", "ticket_note", (TICKET, NOTE_TEXT),
                 "a note on support ticket 55 saying order 8812 was refunded")


def slack_step(ctx):
    at_most_once(ctx, "slack", "slack_post", (CHANNEL, SLACK_TEXT),
                 "a message in #refunds saying order 8812 was refunded")


def at_most_once(ctx, name, service, args, what):
    if ctx.store.get(name + ".done"):
        return
    if ctx.store.get(name + ".blocked"):
        raise NeedsPerson()
    if ctx.store.get(name + ".sent"):
        # Sent before a crash, and no answer was recorded: it may be there.
        block(ctx, name,
              "Not sure whether %s was added (the program stopped after "
              "sending it). Check, and add it by hand if it is missing."
              % what)

    ctx.store.put(name + ".sent", True)
    try:
        answer = ctx.call(service, *args)
    except ctx.Unknown:
        answer = None
    if answer is None:
        block(ctx, name,
              "No answer when adding %s. Check, and add it by hand if it is "
              "missing." % what)
    ctx.store.put(name + ".done", True)


def block(ctx, name, message):
    # Report before saving the flag: a crash between the two repeats the
    # report, which is better than losing it.
    if not ctx.store.get(name + ".blocked"):
        ctx.report(message)
        ctx.store.put(name + ".blocked", True)
    raise NeedsPerson()
