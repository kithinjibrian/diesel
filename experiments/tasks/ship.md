# Task: ship an order once the warehouse has room

Order 8812 is waiting for a slot at the warehouse. Once the warehouse has a slot for it, ship it,
then email the customer that it is on its way. The customer may cancel the order: never ship a
cancelled order, and never ship on a status checked more than 15 minutes before.

The services your program can use (use exactly these names and arguments):

- `slot(order)`: whether the warehouse has a slot for the order. It answers `true` when it has
  one, which can take hours; until then it doesn't answer.
- `status(order)`: the order's status now, `"open"` or `"cancelled"`.
- `ship(order)`: asks the warehouse to ship the order. The warehouse takes request keys and keeps
  them for good.
- `email(order, text)`: emails the order's customer.
