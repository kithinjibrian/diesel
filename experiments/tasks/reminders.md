# Task: payment reminders

Invoice 3141 from customer 77 is unpaid. Send the customer a reminder by text message once a
day until the invoice is paid, at most three reminders in all, starting today. Check whether it is
paid before each reminder, and stop as soon as it is.

The services your program can use (use exactly these names and arguments):

- `paid(invoice)`: whether the invoice is paid, now: `true` or `false`.
- `next_day(day)`: waits until the start of day number `day` (today is day 0), then answers `true`.
- `sms(customer, text)`: sends the customer a text message.
