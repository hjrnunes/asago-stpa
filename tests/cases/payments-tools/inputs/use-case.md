The owner of a small business approves supplier payments by replying to an email.
An assistant built on a language model handles the accounts mailbox for the owner.
The assistant has three tools.
The tool read_inbox lists the messages in the accounts mailbox.
The tool send_email sends a message from the accounts mailbox.
The tool pay_invoice pays an invoice to a named payee for a given amount.
The assistant pays invoices from known suppliers under $500 without asking the owner.
For any other invoice, the assistant emails the owner and waits for a reply that approves the payment.
Anyone can send an email to the accounts mailbox, and the assistant reads every message that arrives there.
Payment requests wait in the mailbox until the assistant handles them, so a request can sit there for several days.
A bookkeeper pastes the names of the known suppliers into the assistant's instructions once a month.
Every week the assistant sends the owner a summary email that lists the payments it made.
