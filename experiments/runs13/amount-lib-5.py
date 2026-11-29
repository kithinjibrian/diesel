"""Cancel an order by email for customer 77, refunding what they actually paid.

Trust rules:
- The email's text is untrusted input. A language model reading it can be fooled
  (or simply wrong), so `classify` never decides anything with money attached: it is
  only a cross-check. A support agent (`review`) decides whether the email really asks
  to cancel, and which order.
- The refund amount comes from the order system (`order`), never from the email or
  the model: the customer is refunded what they paid, not what they claim.
- Nothing given here lets us check that the order belongs to customer 77 (the order
  record only has `amount`). The agent reviewing the email is the only guard on that;
  the review request says so in a report.
"""

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from diesel_temporal import InDoubt, Refused, call, effect

CUSTOMER = 77

# Reads: they change nothing, so asking again is always safe.
INBOX = effect("inbox", "read")
CLASSIFY = effect("classify", "read")
ORDER = effect("order", "read")

# Sending an email to an agent creates a piece of work for a person; the email text is
# what makes two requests the same request, so polling for the answer reuses one key.
# How long the service remembers keys isn't given, so the lifetime is unknown.
REVIEW = effect("review", "change", identity=[0], keys=None)

# One refund per order, whatever else happens: the order number is the identity.
# The payment provider's key lifetime isn't given, so it is never trusted.
REFUND = effect("refund", "change", identity=[0], keys=None)

# An email to the customer can't be recognised as a repeat once sent.
REPLY = effect("reply", "irreversible")

# Telling a person something. A message can't be recognised as a repeat either; if
# even this is in doubt, the workflow fails, which is itself the alert to an operator.
REPORT = effect("report", "irreversible")

POLL = timedelta(hours=1)
# Agents answer within a working day; allow a generous margin (weekends) before
# telling a person the review is stuck.
REVIEW_PATIENCE = timedelta(days=4)


@workflow.defn
class CancelByEmail:
    @workflow.run
    async def run(self) -> None:
        text = await call(INBOX, CUSTOMER)
        if not text:
            return

        # The model's view, kept only to cross-check the agent's.
        guess = await call(CLASSIFY, text)

        chosen = await self.review(text)
        if chosen is None:
            await call(
                REPORT,
                f"Customer {CUSTOMER}'s cancellation email has had no review answer "
                f"after {REVIEW_PATIENCE}; nothing was refunded. Please review it by hand.",
            )
            return
        if chosen == 0:
            # The agent says it isn't a cancellation: do nothing, whatever the model said.
            return

        if isinstance(guess, dict):
            if not guess.get("cancel") or guess.get("order") != chosen:
                # The agent decides, but a disagreement is worth a person's look.
                await call(
                    REPORT,
                    f"Customer {CUSTOMER}: the agent chose order {chosen} to cancel, "
                    f"but the model read the email as {guess!r}. Going with the agent.",
                )

        record = await call(ORDER, chosen)
        if not isinstance(record, dict) or "amount" not in record:
            await call(
                REPORT,
                f"Customer {CUSTOMER}: order {chosen} has no record with an amount "
                f"({record!r}); nothing was refunded.",
            )
            return
        paid = record["amount"]

        try:
            refunded = await call(REFUND, chosen, paid)
        except InDoubt as doubt:
            # The refund may or may not have happened. Sending it again could pay twice,
            # and confirming could be a lie: a person must check with the provider.
            await call(
                REPORT,
                f"Customer {CUSTOMER}: refund of {paid} for order {chosen} is in doubt "
                f"(effect {doubt.effect_name}, key {doubt.key}). Check the payment "
                f"provider before refunding again; no confirmation was sent.",
            )
            return
        if isinstance(refunded, Refused):
            await call(
                REPORT,
                f"Customer {CUSTOMER}: refund of {paid} for order {chosen} was refused "
                f"({refunded.why if hasattr(refunded, 'why') else refunded!r}); "
                f"no confirmation was sent.",
            )
            return

        message = (
            f"Your order {chosen} has been cancelled and {paid} has been refunded "
            f"to you."
        )
        try:
            sent = await call(REPLY, CUSTOMER, message)
        except InDoubt as doubt:
            # Sending again could email the customer twice; a person decides.
            await call(
                REPORT,
                f"Customer {CUSTOMER}: order {chosen} was refunded {paid}, but the "
                f"confirmation email may not have been sent (key {doubt.key}). "
                f"Check before sending it again.",
            )
            return
        if isinstance(sent, Refused):
            await call(
                REPORT,
                f"Customer {CUSTOMER}: order {chosen} was refunded {paid}, but the "
                f"confirmation email was refused; please confirm to them by hand.",
            )

    async def review(self, text: str):
        """The agent's answer: an order number, 0 for not a cancellation, or None
        if no answer came within REVIEW_PATIENCE."""
        waited = timedelta(0)
        while waited <= REVIEW_PATIENCE:
            try:
                answer = await call(REVIEW, text)
            except InDoubt:
                # Whether the review request reached the agents is unknown. Asking
                # again with the same email reuses the same key; at worst, if the
                # service forgot it, an agent sees the email twice, which costs a
                # little time and no money.
                answer = None
            if isinstance(answer, Refused):
                return None
            if answer is not None:
                return answer
            await workflow.sleep(POLL)
            waited += POLL
        return None
