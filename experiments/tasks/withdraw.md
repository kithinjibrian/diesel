# Task: a refund the customer may withdraw

Customer 77 asked for a refund of 400 on order 8812, which needs a manager's approval. Ask the
manager and wait up to 3 days for the decision. The customer may withdraw the request at any
time; if they do before the refund is made, don't refund. If the manager approves and the
request still stands, refund it.

The services your program can use (use exactly these names and arguments):

- `ask_manager(order)`: puts an approval request for the order in the managers' queue.
- `decision(order)`: the manager's answer, `true` to approve or `false` to decline. It answers
  when the manager decides, which can take hours.
- `withdrawn(order)`: whether the customer has withdrawn the request, now: `true` or `false`.
- `refund(order, amount)`: refunds through the payment provider, Stripe, which remembers request
  keys for 24 hours.
