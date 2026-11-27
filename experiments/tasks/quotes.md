# Task: buying from the cheapest supplier

Part 77 is needed. Ask suppliers 1, 2 and 3 for a quote, and order the part from whichever
quoted the lowest price, counting only quotes that arrive within one hour of when you start
asking. After that hour, decide with what you have. If no supplier quoted in time, email
purchasing that no quote came, and order nothing.

The services your program can use (use exactly these names and arguments):

- `quote(supplier, part)`: asks a supplier for a price, and answers with the price when the
  supplier replies. Some suppliers reply in minutes, some take hours, some never reply.
- `order(supplier, part, price)`: places the order. The supplier's system accepts a request id and
  ignores one it has seen.
- `email(text)`: emails the purchasing team.
