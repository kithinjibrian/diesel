# Task: fixing a program that is already running

This program is running in production. It refunds an order, then waits for the customer to
confirm they have sent the goods back:

```
.effect order 1 read
.effect refund 2 change identity 0
.effect confirm 1 read

.function main 0 3
    LOADK   r0, 8812
    EFFECT  r0, order             ; the amount paid
    MOVE    r1, r0
    LOADK   r0, 8812
    EFFECT  r0, refund            ; refunds all of it
    LOADK   r0, 8812
    EFFECT  r0, confirm           ; waits for the customer
    PRINT   r0
    RETNIL
```

It has a bug: the business keeps a restocking fee of 50, so the refund should be the amount paid
less 50. Some runs are paused right now, waiting for the customer's confirmation, and have
already refunded the full amount. When you deploy the fix, those runs will be moved to your fixed
program.

The services your program can use, as effects (use exactly these names and arguments):

- `order(order)`: the amount paid for the order.
- `refund(order, amount)`: refunds through the payment provider; it returns `true` when done.
- `confirm(order)`: waits for the customer to confirm the goods are back.
- `reverse_refund(order, amount, result)`: reverses a refund made earlier, given that refund's
  order and amount and what it returned.

Write the fixed program in diesel assembly. Answer with the program only.
