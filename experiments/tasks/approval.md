# Task: a refund that needs a manager

A customer asked for a refund of 400 on order 8812. Refunds this size need a manager's approval.
Ask the manager, and if they approve, refund the order and email the customer that the refund is
on its way. Managers usually answer within a day; if there's no answer within 3 days, give up
without refunding. If the manager declines, do nothing more.

The services your program can use, as effects (use exactly these names and arguments):

- `ask_manager(order)`: puts an approval request for the order in the managers' queue.
- `decision(order)`: the manager's answer for the order, `true` to approve or `false` to
  decline. It answers when the manager decides.
- `refund(order, amount)`: refunds through the payment provider, Stripe, which remembers request
  keys for 24 hours.
- `email(order, text)`: emails the order's customer.

Write the program in diesel assembly. Answer with the program only.
