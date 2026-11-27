# Task: a refund, recorded everywhere support looks

Order 8812 is being refunded 400. Refund it, then record the refund where support looks: set the
order's status to `"refunded"` in the CRM, add a note to support ticket 55 saying the order was
refunded, and post a message saying so in the `#refunds` channel.

The services your program can use (use exactly these names and arguments):

- `refund(order, amount)`: refunds through the payment provider, Stripe, which remembers request
  keys for 24 hours.
- `crm_status(order, status)`: sets the order's status field in the CRM.
- `ticket_note(ticket, text)`: adds a note to a support ticket. The ticket system has no request
  ids: every call adds another note.
- `slack_post(channel, text)`: posts a message in a channel.
