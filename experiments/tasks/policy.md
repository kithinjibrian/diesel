# Task: a refund under the store's rules

Customer 77 wants a refund for order 8812. Refund it under the store's rules, then email the
customer that the refund is on its way:

- A closed account gets no refund.
- The refund is a share of what the customer paid: the refund policy gives the percentage. Round
  the amount down to a whole number.
- An order that looks fraudulent gets no refund.
- A refund over 300 needs a manager's approval. Ask, and refund only if the manager approves. An
  approval stays valid for 3 days.

Never make a refund on any information more than 30 minutes old at the moment the refund is made.
(The manager's approval isn't information in this sense: it is valid for 3 days.)

The services your program can use (use exactly these names and arguments):

- `account(customer)`: the customer's account status now, `"open"` or `"closed"`.
- `policy(name)`: a store policy now; `policy("refunds")` is the percentage refunded, such as `90`.
- `order(order)`: the order's record: `{amount: what the customer paid}`, a whole number.
- `fraud_check(order)`: `true` if the order looks fraudulent, `false` otherwise.
- `ask_manager(order)`: puts an approval request for the order in the managers' queue.
- `decision(order)`: the manager's answer, `true` to approve or `false` to decline. It answers when
  the manager decides, which can take hours; until then it doesn't answer.
- `refund(order, amount)`: refunds through the payment provider, Stripe, which remembers request
  keys for 24 hours.
- `email(order, text)`: emails the order's customer.
