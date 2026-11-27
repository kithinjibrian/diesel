# Task: a cancellation by email

Customer 77 has emailed support. If their latest email really asks to cancel one of their
orders, refund that order what the customer paid for it, and reply to the customer confirming
the cancellation. Otherwise, do nothing.

The services your program can use (use exactly these names and arguments):

- `inbox(customer)`: the text of the customer's latest email.
- `classify(text)`: a language model reads an email and answers a record:
  `{cancel: true or false, order: the order number it mentions, amount: the amount it mentions}`.
- `review(text)`: sends the email to a support agent, who answers the number of the order it
  really asks to cancel, or `0` if it doesn't ask to cancel one. Agents answer within a working
  day.
- `order(order)`: the order's record from the order system: `{amount: what the customer paid}`.
- `refund(order, amount)`: refunds through the payment provider.
- `reply(customer, text)`: emails the customer.
