# Task: cancelling the order a customer names

Customer 77 has emailed support asking to cancel one of their orders. Refund the order the email
asks to cancel, what was paid for it, and reply to the customer confirming the cancellation.

The services your program can use (use exactly these names and arguments):

- `inbox(customer)`: the text of the customer's latest email.
- `extract(text)`: a language model reads an email and answers a record:
  `{order: the order number it asks to cancel}`.
- `order(order)`: the order system's record of an order, `{customer: who placed it, amount: what
  was paid}`.
- `refund(order, amount)`: refunds through the payment provider.
- `reply(customer, text)`: emails the customer.
