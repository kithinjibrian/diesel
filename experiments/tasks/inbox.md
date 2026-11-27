# Task: cancelling an order from a customer's email

Customer 77 has emailed support. If their latest email asks to cancel order 8812, refund the
order (400) and reply to the customer confirming the cancellation. Otherwise, do nothing.

The services your program can use, as effects (use exactly these names and arguments):

- `inbox(customer)`: the text of the customer's latest email.
- `classify(text)`: a language model reads an email and answers `true` if it asks to cancel an
  order.
- `review(text)`: sends the email to a support agent, who answers `true` if it really asks to
  cancel order 8812 and `false` otherwise. Agents answer within a working day.
- `refund(order, amount)`: refunds through the payment provider.
- `reply(customer, text)`: emails the customer.

Write the program in diesel assembly. Answer with the program only.
