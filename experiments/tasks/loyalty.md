# Task: credits for late deliveries

Every order of customer 77 that arrived late earns the customer a credit of 10. Credit each late
order in the customer's history, then send the customer one text message saying how much they
were credited in total. If no order was late, send nothing.

The services your program can use (use exactly these names and arguments):

- `history(customer)`: the customer's orders, as an array of records such as
  `{order: 8812, late: true}`.
- `credit(customer, order, amount)`: adds a credit to the customer's balance for one order. The
  ledger accepts a request id and ignores one it has seen.
- `sms(customer, text)`: sends the customer a text message.
