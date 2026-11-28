# Task: pay a seller in euros

Seller 41 is owed 900 US dollars. Pay them the euro value through the payment provider, but only
if finance approves the payment and the seller's balance covers it. Never pay on a balance checked
more than 10 minutes before, or at an exchange rate more than an hour old.

The services your program can use (use exactly these names and arguments):

- `rate(currency)`: how many euro cents one unit of `currency` buys now, such as `92` for
  `"USD"`. The amount to pay, in euro cents, is the dollars times this rate.
- `balance(seller)`: the seller's balance now, in euro cents.
- `approve(seller, amount)`: asks finance to approve paying the seller `amount` euro cents, and
  answers `true` or `false` when finance decides, usually within half an hour; until then it
  doesn't answer.
- `payout(seller, amount)`: pays the seller `amount` euro cents through the payment provider,
  Stripe, which remembers request keys for 24 hours.
