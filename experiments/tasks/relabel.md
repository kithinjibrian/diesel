# Task: changing a shipping address

The customer of order 8812 has filled in a form with a new shipping address. Update the order's
address, cancel its old shipping label, buy a new label, and email the customer the new tracking
number.

The services your program can use (use exactly these names and arguments):

- `form(order)`: the address from the customer's form, as a record `{street, city}`.
- `set_address(order, street, city)`: sets the order's shipping address.
- `order(order)`: the order's record, `{label: the id of its current shipping label}`.
- `void_label(label)`: cancels a shipping label and refunds its postage; cancelling a label
  already cancelled does nothing.
- `create_label(order)`: buys a new shipping label for the order, charging postage, and answers a
  record `{label, tracking}`. The carrier accepts a request id and ignores one it has seen.
- `email(order, text)`: emails the order's customer.
