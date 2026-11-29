# Task: a customer reaches gold

Customer 77 has just reached the gold tier. Welcome them: set their tier to `"gold"`, award them
500 loyalty points, open a case for the account team saying the customer was upgraded to gold,
book an introductory call with an account manager, and email the customer to welcome them to gold.

The services your program can use (use exactly these names and arguments):

- `set_tier(customer, tier)`: sets the customer's tier in the CRM.
- `award(customer, points)`: adds points to the customer's loyalty ledger. The ledger takes request
  keys and keeps them for good.
- `open_case(customer, text)`: opens a case for the account team.
- `book_call(customer)`: books an introductory call with an account manager.
- `email(customer, text)`: emails the customer.
