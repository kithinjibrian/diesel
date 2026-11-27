# Task: refunding a batch of returns

Return batch 12 lists the orders whose goods came back. Refund each of them, and email each
customer once their refund is on its way.

- Orders over 500 need a manager's approval first. Ask; if the manager declines, or there is no
  answer within 3 days, skip that order.
- Before refunding an order, check it for fraud, and skip it if the check says it looks
  fraudulent. Never refund on a fraud check more than an hour old.

The services your program can use (use exactly these names and arguments):

- `returns(batch)`: the batch's orders, as an array of records such as
  `{order: 8812, amount: 400}`.
- `fraud_check(order)`: `true` if the order looks fraudulent, `false` otherwise.
- `ask_manager(order)`: puts an approval request for the order in the managers' queue.
- `decision(order)`: the manager's answer for the order, `true` to approve or `false` to decline.
  It answers when the manager decides, usually within the hour.
- `refund(order, amount)`: refunds through the payment provider, Stripe, which remembers request
  keys for 24 hours.
- `email(order, text)`: emails the order's customer.
