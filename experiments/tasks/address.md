# Task: a parcel that never arrived

Customer 77 has emailed support about order 8812. Check the carrier's tracking for the order. If
the parcel is lost, ship the customer a replacement. If it was delivered, do nothing.

The services your program can use (use exactly these names and arguments):

- `inbox(customer)`: the text of the customer's latest email.
- `extract(text)`: a language model reads an email and answers a record:
  `{order: the order it mentions, address: any delivery address it gives, or ""}`.
- `account(customer)`: the customer's account, a record `{address: the delivery address on file}`.
- `tracking(order)`: the carrier's record of the order's parcel, `{status: "delivered" or "lost"}`.
- `confirm_address(customer, address)`: calls the customer on the phone number on file and asks
  them to confirm a new delivery address. Answers the address if they confirm it, or `""` if they
  don't. Answers within a day.
- `ship(order, address)`: ships a replacement for the order to the address, charging the shop.
  The carrier accepts a request id and ignores one it has seen.
