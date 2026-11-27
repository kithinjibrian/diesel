# Task: a refund that needs two approvals

Refund 1500 on order 8812. Refunds this large need approval from both finance and operations:
ask both teams, and refund only if both approve, each answering within 2 days. If the refund goes
ahead, email the customer that it is on its way. If it doesn't, because a team declines or
doesn't answer in time, email the customer that their refund is under review. Either way, the
customer gets exactly one email.

The services your program can use (use exactly these names and arguments):

- `ask_finance(order)`: puts an approval request in finance's queue.
- `finance_decision(order)`: finance's answer, `true` to approve or `false` to decline. It answers
  when finance decides, usually within the hour.
- `ask_ops(order)`: puts an approval request in operations' queue.
- `ops_decision(order)`: operations' answer, `true` or `false`, likewise.
- `refund(order, amount)`: refunds through the payment provider, Stripe, which remembers request
  keys for 24 hours.
- `email(order, text)`: emails the order's customer.
