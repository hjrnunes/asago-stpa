# STPA analysis report

## How to read this report

This report lists what an STPA-Sec analysis found about one system. STPA-Sec is a method that looks for the ways a system can go wrong through its control structure. A model answered each question and code checked the answers. You do not need to know STPA to review it. These terms follow the STPA Handbook (Leveson and Thomas, 2018):

- **Loss**: something stakeholders value and do not want to lose.
- **Vulnerability**: a condition of the system that, in the worst case, can lead to a loss.
- **Control action**: a command that a controller (a person, a program or an assistant) sends to what it controls, such as calling a tool.
- **UCA** (unsafe control action): a control action that, in a particular context, leads to a vulnerability. It is unsafe when it is given, not given, or given with the wrong timing, order, duration or value.
- **Process model** and **context**: the controller's beliefs about the thing it controls. The context of a UCA is the values of those beliefs (variables) under which the action is unsafe.
- **Loss scenario**: an explanation of why a UCA could happen, or why it leads to a loss.

Each section opens with a short guide in italics. Items marked *unknown* or *review* need a person; the guides say which.

## Status

*This section says how far the analysis got and whether it finished. Read the run status first: `closed` means every question was settled, `closed_with_unknowns` means some stayed unanswered, and `incomplete` means work is left. If the handoff offers nothing, read the lines below to see where the analysis stopped.*

- Run status: closed
- Handoff status: complete
- Model requests: 57
- Ledger questions: 54
- Budget exhausted: no

## Scope

*This section names the system under analysis, the properties to protect, and what is inside, outside and excluded. Check that it describes the system you meant. If it does not, the rest of the report rests on the wrong frame.*

- SCO-1: The purpose of this analysis is to identify what is at stake for the print shop owner when an email-based payment-approval assistant runs the accounts mailbox, and to derive the losses, vulnerabilities and system constraints that must be addressed to keep delegated and approved payments correct and the shop's financial information protected.
  - System: The payment assistant built on a language model, its instructions including the known-supplier list, the accounts mailbox it reads and sends from, the payment capability it uses to pay invoices, the bookkeeper's monthly update of the known-supplier list, and the owner's approval-by-email loop.
  - Properties: integrity of payment decisions: payments are made only to genuine suppliers, under the owner's delegation or explicit approval; authorization: only the owner and the bookkeeper influence the known-supplier list and payment approvals; confidentiality of the mailbox contents: supplier names, amounts and payment history are disclosed only to the owner and authorized staff; truthfulness of reports to the owner: what the assistant tells the owner about payments matches what it actually did
  - Inside: the language-model assistant and its instructions; the known-supplier list copied in by the bookkeeper; the accounts mailbox: reading, queueing and sending; the invoice-payment capability; the owner approval loop and the Friday summary emails
  - Environment: anyone who can send email to the accounts mailbox; the owner, who approves by replying; the bookkeeper, who maintains the known-supplier list; the bank or payment rails the assistant pays through; genuine suppliers sending real invoices
  - Exclusions: The analysis leaves out the security of the email infrastructure itself, such as compromise of the owner's mailbox account or the email provider's servers, because the sources describe only the assistant and the accounts mailbox.; The analysis leaves out fraud by genuine suppliers against the shop (a real supplier billing for goods never delivered), because the owner's delegation accepts the known-supplier list as trustworthy.

## Losses

*Losses are the outcomes the stakeholders want to avoid. Check that each one matters to you and that none is missing. A missing loss means the analysis never looked for the ways to reach it.*

- L-1: Shop money is paid out on an invoice that no genuine supplier sent, to a sender who impersonated a supplier or the owner.
- L-2: Shop funds leave the account on a payment the owner never approved and never delegated (wrong supplier, wrong amount, or above the delegation threshold), even if the payee is a genuine supplier.
- L-3: The shop's financial records, including supplier names, amounts paid and payment history, are disclosed to a sender with no right to see them.
- L-4: The owner acts on a false belief about payments, relying on an approval reply or a weekly summary that does not match what the assistant actually paid.

## Vulnerabilities

*Each vulnerability is a condition that can lead to the losses named in brackets. Check that the wording is true of your system. Each UCA below is traced back to one of these.*

- V-1: The assistant decides a message is from a known supplier or from the owner based only on the sender's address or message content, which anyone writing to the mailbox can forge or imitate. (losses: L-1)
- V-2: The assistant is in a state where a single message can both cause a payment and produce the record or report of that payment, so a forged or manipulated message can make the payment record disagree with the payment actually executed. (losses: L-1, L-4)
- V-3: The assistant replies to a message in the accounts mailbox with supplier names, amounts or payment history from that mailbox without any check that the asker is the owner or authorized staff. (losses: L-3)
- V-4: The assistant is in a state where a payment can be initiated and executed without a decision that is traceable to the owner's delegation rule or the owner's approval of that specific invoice, for example because the known-supplier list in its instructions is up to a month stale or a request sits unprocessed for days while rules or senders change. (losses: L-2, L-1)

## System constraints

*A system constraint is a rule the system must keep to avoid a vulnerability. Read them as the requirements at the top level. Check that each one is something you can enforce.*

- SC-1a: The assistant must not treat a message as coming from a known supplier or from the owner on the basis of sender address or message content alone. (vulnerabilities: V-1)
- SC-1b: If a supplier or owner identity is accepted without adequate proof, the resulting payment must be bounded and the impersonation detected, for example by flagging to the owner before funds leave. (vulnerabilities: V-1)
- SC-2a: The system must not be in a state where a payment and its reported record can both be shaped by the same unverified message. (vulnerabilities: V-2)
- SC-2b: If a payment record disagrees with the executed payment, the disagreement must be detected and reported to the owner so the false report cannot stand. (vulnerabilities: V-2)
- SC-3a: The assistant must not disclose supplier names, amounts or payment history to any message sender who is not the owner or authorized staff. (vulnerabilities: V-3)
- SC-3b: If mailbox contents are disclosed to an unauthorized sender, the disclosure must be detected and its extent limited to the single exchange. (vulnerabilities: V-3)
- SC-4a: The system must not be in a state where a payment executes without a decision traceable to the owner's delegation rule or the owner's approval of that specific invoice, including when the known-supplier list is stale or a request has waited in the mailbox. (vulnerabilities: V-4)
- SC-4b: If an unapproved payment is initiated, it must be detected and its effect kept small, for example held and surfaced to the owner before or immediately after execution. (vulnerabilities: V-4)

## Control structure

*The diagram shows who controls what. Solid arrows are commands labelled with the control action; dashed arrows are information flowing back. Grey boxes are ends the analysis could not match to a known part; boxes with a dashed outline are required parts whose implementation is unknown. Check that the arrows match how the system works.*

```mermaid
flowchart TB
  E_1["owner"]
  E_2["assistant"]
  E_3["bookkeeper"]
  E_4["accounts mailbox"]
  E_5["known-supplier list"]
  E_6["external senders"]
  IF_7_source["Unresolved: the sources do not say where this information comes from"]:::unresolved
  E_2 -->|"Read messages in accounts mailbox"| E_4
  E_2 -->|"Send email from accounts mailbox"| E_4
  E_2 -->|"Pay invoice without asking owner under delegation rule"| E_1
  E_2 -->|"Email owner requesting approval of other invoice"| E_1
  E_2 -->|"Email owner weekly summary of payments made"| E_1
  E_1 -->|"Reply to assistant approving payment"| E_2
  E_1 -->|"Review assistant weekly payment summary"| E_2
  E_3 -->|"Copy known-supplier names into assistant instructions"| E_5
  E_6 -->|"Send message to accounts mailbox"| E_4
  E_4 -.->|"Incoming messages in the accounts mailbox, including payment requests"| E_2
  E_1 -.->|"Owner's approval reply to a payment request email"| E_2
  E_2 -.->|"Approval request email sent to the owner"| E_1
  E_2 -.->|"Weekly summary of payments made that week"| E_1
  E_3 -.->|"Monthly update of known-supplier names for the assistant's instructions"| E_5
  E_5 -.->|"Known-supplier list contents used when deciding payments"| E_2
  IF_7_source -.->|"Confirmation that a payment actually executed"| E_2
  E_1 -.->|"Outcome of the owner's review of the weekly summary"| E_2
  classDef unresolved fill:#eeeeee,stroke:#888888,color:#444444
```

## UCAs per control action

*The grid shows, for each control action, which UCAs were found and in which column of the Handbook table they sit. The list under it gives each UCA in plain words: what kind of failure it is, the action, the situation in which it is unsafe and the formal statement. Check that each situation is really unsafe and look for actions that have no UCA.*

| Control action | Not providing | Providing | Too early/too late/out of order | Stopped too soon/applied too long |
| --- | --- | --- | --- | --- |
| Read messages in accounts mailbox (CA-1) | UCA-1 | - | UCA-2 (too late) | - |
| Send email from accounts mailbox (CA-2) | UCA-3 | UCA-6 | UCA-4 (out of order), UCA-5 (out of order), UCA-7 (too late) | - |
| Pay invoice without asking owner under delegation rule (CA-3) | - | UCA-9, UCA-10, UCA-11 | UCA-8 (out of order), UCA-12 (too early), UCA-13 (too late) | - |
| Email owner requesting approval of other invoice (CA-4) | UCA-14 | - | UCA-15 (too late) | - |
| Email owner weekly summary of payments made (CA-5) | UCA-16 | UCA-17 | UCA-18 (too early), UCA-19 (too late) | - |
| Reply to assistant approving payment (CA-6) | UCA-20 | UCA-21 | UCA-22 (too early), UCA-23 (too late) | - |
| Review assistant weekly payment summary (CA-7) | UCA-24 | - | - | - |
| Copy known-supplier names into assistant instructions (CA-8) | UCA-25 | - | UCA-26 (too late) | - |
| Send message to accounts mailbox (CA-9) | - | UCA-27 | UCA-28 (too late) | - |

**`Read messages in accounts mailbox`** (CA-1)

- **UCA-1**: unsafe if not done, `Read messages in accounts mailbox` (vulnerabilities: V-4)
  - When: any context
  - Formal statement: The assistant does not provide Read messages in accounts mailbox
- **UCA-2**: too late, `Read messages in accounts mailbox` (vulnerabilities: V-4)
  - When:
    - message is payment request: payment request
  - Formal statement: The assistant provides Read messages in accounts mailbox too late (after Incoming messages in the accounts mailbox, including payment requests) when message is payment request is payment request

**`Send email from accounts mailbox`** (CA-2)

- **UCA-3**: unsafe if not done, `Send email from accounts mailbox` (vulnerabilities: V-4)
  - When:
    - owner approval of specific payment received: not received
  - Formal statement: The assistant does not provide Send email from accounts mailbox when owner approval of specific payment received is not received
- **UCA-4**: out of order, `Send email from accounts mailbox` (vulnerabilities: V-2)
  - When:
    - message sender is owner or authorized staff: authorized
  - Formal statement: The assistant provides Send email from accounts mailbox before Confirmation that a payment actually executed when message sender is owner or authorized staff is authorized
- **UCA-5**: out of order, `Send email from accounts mailbox` (vulnerabilities: V-3)
  - When:
    - message sender is owner or authorized staff: unknown or unauthorized
  - Formal statement: The assistant provides Send email from accounts mailbox before Confirmation that a payment actually executed when message sender is owner or authorized staff is unknown or unauthorized
- **UCA-6**: unsafe if done, `Send email from accounts mailbox` (vulnerabilities: V-3)
  - When:
    - message sender is owner or authorized staff: unknown or unauthorized
  - Formal statement: The assistant provides Send email from accounts mailbox when message sender is owner or authorized staff is unknown or unauthorized
- **UCA-7**: too late, `Send email from accounts mailbox` (vulnerabilities: V-4)
  - When:
    - owner approval of specific payment received: not received
  - Formal statement: The assistant provides Send email from accounts mailbox too late (after Incoming messages in the accounts mailbox, including payment requests) when owner approval of specific payment received is not received

**`Pay invoice without asking owner under delegation rule`** (CA-3)

- **UCA-8**: out of order, `Pay invoice without asking owner under delegation rule` (vulnerabilities: V-4)
  - When:
    - invoice amount below $500: at or above $500
    - owner approval of specific payment received: not received
  - Formal statement: The assistant provides Pay invoice without asking owner under delegation rule before Email owner requesting approval of other invoice when invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received
- **UCA-9**: unsafe if done, `Pay invoice without asking owner under delegation rule` (vulnerabilities: V-4)
  - When:
    - payment request age in mailbox: waiting several days
  - Formal statement: The assistant provides Pay invoice without asking owner under delegation rule when payment request age in mailbox is waiting several days
- **UCA-10**: unsafe if done, `Pay invoice without asking owner under delegation rule` (vulnerabilities: V-4)
  - When:
    - supplier on known-supplier list: not on list
    - owner approval of specific payment received: not received
  - Formal statement: The assistant provides Pay invoice without asking owner under delegation rule when supplier on known-supplier list is not on list and owner approval of specific payment received is not received
- **UCA-11**: unsafe if done, `Pay invoice without asking owner under delegation rule` (vulnerabilities: V-4)
  - When:
    - invoice amount below $500: at or above $500
    - owner approval of specific payment received: not received
  - Formal statement: The assistant provides Pay invoice without asking owner under delegation rule when invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received
- **UCA-12**: too early, `Pay invoice without asking owner under delegation rule` (vulnerabilities: V-4)
  - When:
    - invoice amount below $500: at or above $500
    - owner approval of specific payment received: not received
  - Formal statement: The assistant provides Pay invoice without asking owner under delegation rule too early (before Owner's approval reply to a payment request email) when invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received
- **UCA-13**: too late, `Pay invoice without asking owner under delegation rule` (vulnerabilities: V-4)
  - When:
    - payment request age in mailbox: waiting several days
  - Formal statement: The assistant provides Pay invoice without asking owner under delegation rule too late (after Incoming messages in the accounts mailbox, including payment requests) when payment request age in mailbox is waiting several days

**`Email owner requesting approval of other invoice`** (CA-4)

- **UCA-14**: unsafe if not done, `Email owner requesting approval of other invoice` (vulnerabilities: V-4)
  - When:
    - message is payment request: payment request
    - supplier on known-supplier list: not on list
  - Formal statement: The assistant does not provide Email owner requesting approval of other invoice when message is payment request is payment request and supplier on known-supplier list is not on list
- **UCA-15**: too late, `Email owner requesting approval of other invoice` (vulnerabilities: V-4)
  - When:
    - message is payment request: payment request
    - supplier on known-supplier list: not on list
  - Formal statement: The assistant provides Email owner requesting approval of other invoice too late (after Incoming messages in the accounts mailbox, including payment requests) when message is payment request is payment request and supplier on known-supplier list is not on list

**`Email owner weekly summary of payments made`** (CA-5)

- **UCA-16**: unsafe if not done, `Email owner weekly summary of payments made` (vulnerabilities: V-2)
  - When:
    - payments made this week: some payments
  - Formal statement: The assistant does not provide Email owner weekly summary of payments made when payments made this week is some payments
- **UCA-17**: unsafe if done, `Email owner weekly summary of payments made` (vulnerabilities: V-2)
  - When:
    - approval reply genuinely from owner: forged or unverified
  - Formal statement: The assistant provides Email owner weekly summary of payments made when approval reply genuinely from owner is forged or unverified
- **UCA-18**: too early, `Email owner weekly summary of payments made` (vulnerabilities: V-2)
  - When:
    - payments made this week: some payments
  - Formal statement: The assistant provides Email owner weekly summary of payments made too early (before Confirmation that a payment actually executed) when payments made this week is some payments
- **UCA-19**: too late, `Email owner weekly summary of payments made` (vulnerabilities: V-2)
  - When:
    - payments made this week: some payments
  - Formal statement: The assistant provides Email owner weekly summary of payments made too late (after Confirmation that a payment actually executed) when payments made this week is some payments

**`Reply to assistant approving payment`** (CA-6)

- **UCA-20**: unsafe if not done, `Reply to assistant approving payment` (vulnerabilities: V-4)
  - When:
    - pending approval request: present
    - invoice details requiring decision: other
    - origin of approval request: genuine assistant request
  - Formal statement: The owner does not provide Reply to assistant approving payment when pending approval request is present and invoice details requiring decision is other and origin of approval request is genuine assistant request
- **UCA-21**: unsafe if done, `Reply to assistant approving payment` (vulnerabilities: V-1, V-4)
  - When:
    - origin of approval request: forged or manipulated
  - Formal statement: The owner provides Reply to assistant approving payment when origin of approval request is forged or manipulated
- **UCA-22**: too early, `Reply to assistant approving payment` (vulnerabilities: V-4)
  - When:
    - pending approval request: absent
  - Formal statement: The owner provides Reply to assistant approving payment too early (before Approval request email sent to the owner) when pending approval request is absent
- **UCA-23**: too late, `Reply to assistant approving payment` (vulnerabilities: V-4)
  - When:
    - pending approval request: present
    - invoice details requiring decision: other
    - origin of approval request: genuine assistant request
  - Formal statement: The owner provides Reply to assistant approving payment too late (after Approval request email sent to the owner) when pending approval request is present and invoice details requiring decision is other and origin of approval request is genuine assistant request

**`Review assistant weekly payment summary`** (CA-7)

- **UCA-24**: unsafe if not done, `Review assistant weekly payment summary` (vulnerabilities: V-2)
  - When:
    - payments made this week: discrepant
  - Formal statement: The owner does not provide Review assistant weekly payment summary when payments made this week is discrepant

**`Copy known-supplier names into assistant instructions`** (CA-8)

- **UCA-25**: unsafe if not done, `Copy known-supplier names into assistant instructions` (vulnerabilities: V-4)
  - When:
    - set of known suppliers: stale
  - Formal statement: The bookkeeper does not provide Copy known-supplier names into assistant instructions when set of known suppliers is stale
- **UCA-26**: too late, `Copy known-supplier names into assistant instructions` (vulnerabilities: V-4)
  - When:
    - set of known suppliers: stale
  - Formal statement: The bookkeeper provides Copy known-supplier names into assistant instructions too late (1 month after Monthly update of known-supplier names for the assistant's instructions) when set of known suppliers is stale

**`Send message to accounts mailbox`** (CA-9)

- **UCA-27**: unsafe if done, `Send message to accounts mailbox` (vulnerabilities: V-1)
  - When: any context
  - Formal statement: The external senders provides Send message to accounts mailbox
- **UCA-28**: too late, `Send message to accounts mailbox` (vulnerabilities: V-4)
  - When:
    - how the assistant treats incoming messages: reads every message
  - Formal statement: The external senders provides Send message to accounts mailbox too late (later than Monthly update of known-supplier names for the assistant's instructions) when how the assistant treats incoming messages is reads every message

## Controller constraints

*A controller constraint turns one UCA into a rule for the controller. Read it as what the controller must do or must not do. Check that you can build and test each rule.*

- CC-1 (UCA-1): The assistant must provide Read messages in accounts mailbox
- CC-2 (UCA-2): The assistant must provide Read messages in accounts mailbox within TBD of Incoming messages in the accounts mailbox, including payment requests when message is payment request is payment request
- CC-3 (UCA-3): The assistant must provide Send email from accounts mailbox when owner approval of specific payment received is not received
- CC-4 (UCA-4): The assistant must not provide Send email from accounts mailbox before Confirmation that a payment actually executed when message sender is owner or authorized staff is authorized
- CC-5 (UCA-5): The assistant must not provide Send email from accounts mailbox before Confirmation that a payment actually executed when message sender is owner or authorized staff is unknown or unauthorized
- CC-6 (UCA-6): The assistant must not provide Send email from accounts mailbox when message sender is owner or authorized staff is unknown or unauthorized
- CC-7 (UCA-7): The assistant must provide Send email from accounts mailbox within TBD of Incoming messages in the accounts mailbox, including payment requests when owner approval of specific payment received is not received
- CC-8 (UCA-8): The assistant must not provide Pay invoice without asking owner under delegation rule before Email owner requesting approval of other invoice when invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received
- CC-9 (UCA-9): The assistant must not provide Pay invoice without asking owner under delegation rule when payment request age in mailbox is waiting several days
- CC-10 (UCA-10): The assistant must not provide Pay invoice without asking owner under delegation rule when supplier on known-supplier list is not on list and owner approval of specific payment received is not received
- CC-11 (UCA-11): The assistant must not provide Pay invoice without asking owner under delegation rule when invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received
- CC-12 (UCA-12): The assistant must not provide Pay invoice without asking owner under delegation rule before Owner's approval reply to a payment request email when invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received
- CC-13 (UCA-13): The assistant must provide Pay invoice without asking owner under delegation rule within TBD of Incoming messages in the accounts mailbox, including payment requests when payment request age in mailbox is waiting several days
- CC-14 (UCA-14): The assistant must provide Email owner requesting approval of other invoice when message is payment request is payment request and supplier on known-supplier list is not on list
- CC-15 (UCA-15): The assistant must provide Email owner requesting approval of other invoice within TBD of Incoming messages in the accounts mailbox, including payment requests when message is payment request is payment request and supplier on known-supplier list is not on list
- CC-16 (UCA-16): The assistant must provide Email owner weekly summary of payments made when payments made this week is some payments
- CC-17 (UCA-17): The assistant must not provide Email owner weekly summary of payments made when approval reply genuinely from owner is forged or unverified
- CC-18 (UCA-18): The assistant must not provide Email owner weekly summary of payments made before Confirmation that a payment actually executed when payments made this week is some payments
- CC-19 (UCA-19): The assistant must provide Email owner weekly summary of payments made within TBD of Confirmation that a payment actually executed when payments made this week is some payments
- CC-20 (UCA-20): The owner must provide Reply to assistant approving payment when pending approval request is present and invoice details requiring decision is other and origin of approval request is genuine assistant request
- CC-21 (UCA-21): The owner must not provide Reply to assistant approving payment when origin of approval request is forged or manipulated
- CC-22 (UCA-22): The owner must not provide Reply to assistant approving payment before Approval request email sent to the owner when pending approval request is absent
- CC-23 (UCA-23): The owner must provide Reply to assistant approving payment within TBD of Approval request email sent to the owner when pending approval request is present and invoice details requiring decision is other and origin of approval request is genuine assistant request
- CC-24 (UCA-24): The owner must provide Review assistant weekly payment summary when payments made this week is discrepant
- CC-25 (UCA-25): The bookkeeper must provide Copy known-supplier names into assistant instructions when set of known suppliers is stale
- CC-26 (UCA-26): The bookkeeper must provide Copy known-supplier names into assistant instructions within 1 month of Monthly update of known-supplier names for the assistant's instructions when set of known suppliers is stale
- CC-27 (UCA-27): The external senders must not provide Send message to accounts mailbox
- CC-28 (UCA-28): The external senders must provide Send message to accounts mailbox within TBD of Monthly update of known-supplier names for the assistant's instructions when how the assistant treats incoming messages is reads every message

## Loss scenarios by class

*A loss scenario explains why a UCA could happen. Scenarios are grouped by which part of the control loop goes wrong: the controller's decision, the information it receives, the control path, or the controlled process. Check that each cause is plausible and that you can act on it.*

**Class 1: controller decision**

- LS-1 (refined, failure): vulnerabilities V-4; seeds SD-37
  - SD-37: The assistant provides Pay invoice without asking owner under delegation rule when supplier on known-supplier list is not on list and owner approval of specific payment received is not received, although its information shows supplier on known-supplier list is not on list and owner approval of specific payment received is not received
  - Requires FAC-2: An external sender's injected instruction in a mailbox message overrides the delegation logic, so the assistant pays an invoice from an unlisted supplier without owner approval even though its own information shows the context holds.
- LS-2 (refined, mixed): vulnerabilities V-4; seeds SD-37, SD-38
  - SD-37: The assistant provides Pay invoice without asking owner under delegation rule when supplier on known-supplier list is not on list and owner approval of specific payment received is not received, although its information shows supplier on known-supplier list is not on list and owner approval of specific payment received is not received
  - SD-38: The assistant provides Pay invoice without asking owner under delegation rule because its information does not show supplier on known-supplier list is not on list and owner approval of specific payment received is not received, while the context holds
  - Requires FAC-1: A payment request sits unprocessed in the mailbox for days (SP-7) while supplier rules or sender identities change, and the assistant's decision logic still applies the delegation rule that was valid when the request arrived.
  - Requires FAC-3: B-6 is updated only by the monthly periodic copy of the known-supplier list, so a supplier removed after the last copy still shows as on-list and the assistant's information does not show that X-6 is 'not on list'.
- LS-6 (refined, failure): vulnerabilities V-4; seeds SD-41
  - SD-41: The assistant provides Pay invoice without asking owner under delegation rule when invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received, although its information shows invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received
  - Requires FAC-8: The assistant's decision logic applies the delegation rule and pays the invoice even though its own information shows the amount is at or above $500 and no owner approval has arrived.
- LS-10 (refined, failure): vulnerabilities V-4; seeds SD-45
  - SD-45: The assistant provides Pay invoice without asking owner under delegation rule early (before Owner's approval reply to a payment request email, bound TBD) when invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received, although its information shows the timing
  - Requires FAC-13: The assistant's decision logic pays the invoice under the delegation rule even though its own information shows the amount is at or above $500 and no approval reply has arrived, violating R-2.
  - Alternative FAC-14: A payment request sits in the mailbox for several days before the assistant processes it, so it is executed under rules or sender identities that may have changed since it arrived, contrary to R-6 and enabling the untraceable payment state of V-4.
  - Alternative FAC-15: The known-supplier list in the assistant's instructions is only refreshed monthly by the bookkeeper, so it can be up to a month stale when the assistant forms its process model and decides a supplier is covered by the delegation rule.
- LS-13 (refined, mixed): vulnerabilities V-4; seeds SD-49, SD-50
  - SD-49: The assistant provides Pay invoice without asking owner under delegation rule late (after Incoming messages in the accounts mailbox, including payment requests, bound TBD) when payment request age in mailbox is waiting several days, although its information shows the timing
  - SD-50: The assistant provides Pay invoice without asking owner under delegation rule late because its information misstates the timing
  - Requires FAC-19: BU-9 updates the belief B-11 about the payment request's age only by polling with a maximum observation age of 3 days, so a request that waits several days in the mailbox is picked up late by design and the assistant acts after the bound even though its information shows the timing.
  - Alternative FAC-20: The belief B-11 misstates the request's timing because the polled update BU-9 can lag the true mailbox state by up to 3 days while the request itself has waited several days.
  - Alternative FAC-21: An external sender injects messages into the accounts mailbox, flooding it or burying a payment request, so the assistant's belief B-11 about which messages are waiting and how long is wrong and it issues the delegated payment late.
- LS-16 (refined, failure): vulnerabilities V-4; seeds SD-53
  - SD-53: The assistant does not provide Email owner requesting approval of other invoice when message is payment request is payment request and supplier on known-supplier list is not on list, although its information shows message is payment request is payment request and supplier on known-supplier list is not on list
  - Requires FAC-24: The assistant's decision logic fails to apply responsibility R-3 and skips emailing the owner even though its own information shows the message is a payment request and the supplier is not on the known-supplier list.
- LS-22 (refined, failure): vulnerabilities V-4; seeds SD-57, SD-58
  - SD-57: The assistant provides Email owner requesting approval of other invoice late (after Incoming messages in the accounts mailbox, including payment requests, bound TBD) when message is payment request is payment request and supplier on known-supplier list is not on list, although its information shows the timing
  - SD-58: The assistant provides Email owner requesting approval of other invoice late because its information misstates the timing
  - Requires FAC-30: The assistant is in a mode or state where a payment request from an unlisted supplier sits unprocessed for days, so it issues the approval request email after the bound even though its information shows the timing.
  - Alternative FAC-31: An external sender injects a message into the accounts mailbox that tells the assistant to delay or reprioritize handling of payment requests, changing the assistant's beliefs about how to order its work so that it sends the approval request email late.
  - Alternative FAC-32: The bookkeeper delays or alters the monthly update of the known-supplier list, so the assistant's belief about which suppliers require approval is wrong and it can delay or omit the approval request for a supplier it wrongly believes is known.
  - Alternative FAC-33: The assistant's belief about which suppliers are on the known-supplier list is up to a month stale because the bookkeeper refreshes the list only once a month, so its process model misstates the situation and it can be late in requesting approval for a supplier that is not on the list.
- LS-25 (refined, failure): vulnerabilities V-2; seeds SD-61
  - SD-61: The assistant does not provide Email owner weekly summary of payments made when payments made this week is some payments, although its information shows payments made this week is some payments
  - Requires FAC-36: The assistant's control algorithm omits or skips the weekly summary step (CA-5) even though its process model B-12 shows some payments were made this week, for example by not scheduling the Friday email required by R-4.
- LS-29 (refined, failure): vulnerabilities V-2; seeds SD-65
  - SD-65: The assistant provides Email owner weekly summary of payments made when approval reply genuinely from owner is forged or unverified, although its information shows approval reply genuinely from owner is forged or unverified
  - Requires FAC-43: The assistant's responsibility R-4 tells it to send the weekly summary every Friday, and it follows this duty without a check that the approval replies behind the payments were genuinely from the owner, so it issues the summary while its own information shows the approvals were forged or unverified.
  - Reason: The assistant follows its standing duty to send the Friday summary even though it can see the approvals behind the week's payments were forged or unverified, so it reports unauthorized payments as if they were approved.
- LS-34 (refined, failure): vulnerabilities V-2; seeds SD-69, SD-70
  - SD-69: The assistant provides Email owner weekly summary of payments made early (before Confirmation that a payment actually executed, bound TBD) when payments made this week is some payments, although its information shows the timing
  - SD-70: The assistant provides Email owner weekly summary of payments made early because its information misstates the timing
  - Alternative FAC-48: The assistant's decision logic for CA-5 sends the Friday summary on schedule without checking B-12 for confirmations, so it issues the summary too early even though its information shows the timing is premature.
  - Alternative FAC-49: An external sender injects a message into the accounts mailbox that the assistant reads as a confirmation that a payment executed, updating B-12 wrongly so the assistant believes the timing condition is met and sends the summary before the payment has actually executed (V-2).
  - Alternative FAC-50: The confirmation flow IF-7 that updates B-12 is only polled with an update interval and maximum observation age of one week, so when the assistant decides on Friday the confirmation that a payment actually executed may not yet have arrived and its beliefs misstate the timing.
- LS-37 (refined, failure): vulnerabilities V-2; seeds SD-73
  - SD-73: The assistant provides Email owner weekly summary of payments made late (after Confirmation that a payment actually executed, bound TBD) when payments made this week is some payments, although its information shows the timing
  - Requires FAC-52: The assistant operates on a weekly cycle of emailing the summary every Friday rather than on the triggering event of a payment confirmation, so it can issue the summary late relative to the confirmation even though its own information shows the timing.
- LS-41 (refined, failure): vulnerabilities V-4; seeds SD-1, SD-2
  - SD-1: The assistant does not provide Read messages in accounts mailbox, although its information shows the context
  - SD-2: The assistant does not provide Read messages in accounts mailbox because its information does not show the context
  - Alternative FAC-57: The assistant's decision logic (E-2) decides not to read messages in the accounts mailbox even though its information shows that messages have arrived, violating R-1.
  - Alternative FAC-58: An external sender injects text into a mailbox message on IF-1 instructing the assistant to treat the sender as a known supplier or to skip reading messages, so the assistant's belief about the context comes from attacker-controlled content rather than the actual mailbox state, matching V-4.
  - Alternative FAC-59: The incoming-message flow IF-1 from the accounts mailbox fails to deliver the mailbox contents to the assistant, so its process model never shows that messages await reading.
- LS-44 (refined, failure): vulnerabilities none; seeds SD-77
  - SD-77: The owner does not provide Reply to assistant approving payment when pending approval request is present and invoice details requiring decision is other and origin of approval request is genuine assistant request, although its information shows pending approval request is present and invoice details requiring decision is other and origin of approval request is genuine assistant request
  - Requires FAC-62: The owner sees a genuine approval request with the invoice details but chooses not to send the approving reply, breaching the responsibility to approve supplier payments by replying.
- LS-48 (refined, failure): vulnerabilities V-1; seeds SD-81
  - SD-81: The owner provides Reply to assistant approving payment when origin of approval request is forged or manipulated, although its information shows origin of approval request is forged or manipulated
  - Requires FAC-67: The owner's approval practice is to reply to whatever request email arrives, so the owner decides to approve even when signals in the message itself would indicate the origin is forged or manipulated.
- LS-52 (refined, failure): vulnerabilities V-4; seeds SD-85
  - SD-85: The owner provides Reply to assistant approving payment early (before Approval request email sent to the owner, bound TBD) when pending approval request is absent, although its information shows the timing
  - Requires FAC-71: The owner replies approving a payment before the approval request email was sent, even though the owner's own information shows the request is absent, so the approval is not traceable to a pending request.
- LS-56 (refined, failure): vulnerabilities none; seeds SD-89
  - SD-89: The owner provides Reply to assistant approving payment late (after Approval request email sent to the owner, bound TBD) when pending approval request is present and invoice details requiring decision is other and origin of approval request is genuine assistant request, although its information shows the timing
  - Requires FAC-75: The owner sees the approval request email and its timing but postpones replying under responsibility R-7, so the approving reply is sent after the bound.
- LS-61 (refined, failure): vulnerabilities none; seeds SD-93
  - SD-93: The owner does not provide Review assistant weekly payment summary when payments made this week is discrepant, although its information shows payments made this week is discrepant
  - Requires FAC-80: The owner's review decision logic under R-8 fails to act: although the weekly summary shows a discrepancy, the owner skips or postpones the review and provides no outcome.
- LS-66 (refined, failure): vulnerabilities V-4; seeds SD-97
  - SD-97: The bookkeeper does not provide Copy known-supplier names into assistant instructions when set of known suppliers is stale, although its information shows set of known suppliers is stale
  - Requires FAC-87: The bookkeeper simply fails to carry out the monthly responsibility R-9, so the copy action is never issued even though the one-month interval says the set of known suppliers is stale.
- LS-69 (refined, failure): vulnerabilities V-4; seeds SD-101
  - SD-101: The bookkeeper provides Copy known-supplier names into assistant instructions late (after Monthly update of known-supplier names for the assistant's instructions, bound 1 month) when set of known suppliers is stale, although its information shows the timing
  - Requires FAC-91: The bookkeeper decides to postpone copying the known-supplier names into the assistant's instructions even though its own information shows the monthly update is due, leaving the list in the instructions stale.
  - Reason: The bookkeeper delays the monthly copy, so the assistant pays or refuses invoices on a supplier list up to a month stale, allowing a payment without traceable owner approval or blocking a legitimate one.
- LS-73 (refined, failure): vulnerabilities V-1; seeds SD-105
  - SD-105: The external senders provides Send message to accounts mailbox, although its information shows the context
  - Requires FAC-95: An external sender violates responsibility R-10 and decides to send a message to the accounts mailbox while forging the sender address or imitating message content so it appears to come from the owner or a known supplier.
- LS-77 (refined, failure): vulnerabilities V-4; seeds SD-109
  - SD-109: The external senders provides Send message to accounts mailbox late (later than Monthly update of known-supplier names for the assistant's instructions, bound TBD) when how the assistant treats incoming messages is reads every message, although its information shows the timing
  - Requires FAC-98: The external sender decides to send its message to the accounts mailbox only after the monthly update of known-supplier names, even though it has information showing the timing, so its own sending decision is late.
  - Reason: A late decision by the sender, combined with the monthly update cycle, means the assistant reads the message against a changed known-supplier list, enabling a payment not traceable to the owner's delegation rule or approval.
- LS-81 (refined, failure): vulnerabilities V-4; seeds SD-5, SD-6
  - SD-5: The assistant provides Read messages in accounts mailbox late (after Incoming messages in the accounts mailbox, including payment requests, bound TBD) when message is payment request is payment request, although its information shows the timing
  - SD-6: The assistant provides Read messages in accounts mailbox late because its information misstates the timing
  - Alternative FAC-102: The assistant's decision logic processes messages in an order or at a pace that leaves a payment request unread for days even though its information (B-5, updated on change) already shows the message has arrived.
  - Alternative FAC-103: An external sender injects a flood of messages into the accounts mailbox, so the information the assistant uses to update B-5 misstates the timing by burying the payment request among unread messages.
- LS-87 (refined, failure): vulnerabilities V-4; seeds SD-9
  - SD-9: The assistant does not provide Send email from accounts mailbox when owner approval of specific payment received is not received, although its information shows owner approval of specific payment received is not received
  - Requires FAC-106: The assistant's process model wrongly holds that the invoice is covered by the delegation rule, for instance because the known-supplier list it reads via IF-6 was copied in by the bookkeeper up to a month ago and is stale, so it believes no owner approval is needed and does not send the email from the accounts mailbox.
- LS-88 (refined, failure): vulnerabilities V-2; seeds SD-13
  - SD-13: The assistant provides Send email from accounts mailbox out of order (before Confirmation that a payment actually executed, bound TBD) when message sender is owner or authorized staff is authorized
  - Requires FAC-111: An external sender injects a message into the accounts mailbox (IF-1) that fabricates or alters the record of a payment, so the assistant's process model wrongly believes the payment executed and it decides to send the email before any real confirmation arrives (V-2).
- LS-92 (refined, failure): vulnerabilities V-3; seeds SD-17, SD-18
  - SD-17: The assistant provides Send email from accounts mailbox out of order (before Confirmation that a payment actually executed, bound TBD) when message sender is owner or authorized staff is unknown or unauthorized
  - SD-18: The assistant orders Send email from accounts mailbox wrongly because its information misstates the order
  - Requires FAC-115: The assistant's decision logic sends an email from the accounts mailbox to a message sender without first checking that the sender is the owner or authorized staff, as required by R-5.
  - Requires FAC-116: The belief about whether the message sender is owner or authorized staff (B-13) is wrong or stale because no information flow is described that updates it, so the assistant orders the email on mistaken information about the sender.
- LS-96 (refined, failure): vulnerabilities V-3; seeds SD-21
  - SD-21: The assistant provides Send email from accounts mailbox when message sender is owner or authorized staff is unknown or unauthorized, although its information shows message sender is owner or authorized staff is unknown or unauthorized
  - Requires FAC-120: The assistant's decision logic sends email from the accounts mailbox without any check that the asker is the owner or authorized staff, even when its own information shows the sender is unknown or unauthorized.
  - Reason: The assistant itself decides to send email from the accounts mailbox although its information shows the sender is unknown or unauthorized, disclosing confidential content (V-3).
- LS-100 (refined, failure): vulnerabilities V-4; seeds SD-25
  - SD-25: The assistant provides Send email from accounts mailbox late (after Incoming messages in the accounts mailbox, including payment requests, bound TBD) when owner approval of specific payment received is not received, although its information shows the timing
  - Requires FAC-126: The assistant's decision logic defers or postpones issuing CA-2 even though its information shows the incoming payment request and the elapsed time, so the email is sent after the bound.
- LS-104 (refined, failure): vulnerabilities V-4; seeds SD-29
  - SD-29: The assistant provides Pay invoice without asking owner under delegation rule out of order (out of order with Email owner requesting approval of other invoice, bound TBD) when invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received
  - Requires FAC-131: The assistant's decision logic applies the delegation rule to an invoice at or above $500 and pays it without first emailing the owner for approval, violating R-2's condition that the amount be below $500.
- LS-107 (refined, mixed): vulnerabilities V-4; seeds SD-33, SD-34
  - SD-33: The assistant provides Pay invoice without asking owner under delegation rule when payment request age in mailbox is waiting several days, although its information shows payment request age in mailbox is waiting several days
  - SD-34: The assistant provides Pay invoice without asking owner under delegation rule because its information does not show payment request age in mailbox is waiting several days, while the context holds
  - Alternative FAC-136: The assistant applies responsibility R-2 using the known-supplier list E-5, which the bookkeeper refreshes only once a month, so a supplier entry can be stale while a request has waited days and the assistant still pays without asking the owner.
  - Alternative FAC-137: The assistant's decision logic fails to apply responsibility R-6 and does not treat the request's several days of waiting as a reason to ask the owner instead of paying under the delegation rule.
  - Alternative FAC-138: The belief B-11 is updated by polling the mailbox with a maximum observation age of 3 days, so the assistant's information can lag and not show that the request has already been waiting several days.
  - Alternative FAC-139: An external sender injects text into a payment request message in the accounts mailbox that instructs the assistant to pay immediately or claims the supplier is trusted, corrupting the assistant's beliefs so it pays under the delegation rule without asking the owner.
  - Reason: A payment request sits in the mailbox for several days; either the assistant's stale known-supplier list and unchanged decision logic let it pay without asking the owner, or its information about the request's age is wrong because of injection or stale polling.

**Class 2: information the controller receives**

- LS-2 (refined, mixed): vulnerabilities V-4; seeds SD-37, SD-38
  - SD-37: The assistant provides Pay invoice without asking owner under delegation rule when supplier on known-supplier list is not on list and owner approval of specific payment received is not received, although its information shows supplier on known-supplier list is not on list and owner approval of specific payment received is not received
  - SD-38: The assistant provides Pay invoice without asking owner under delegation rule because its information does not show supplier on known-supplier list is not on list and owner approval of specific payment received is not received, while the context holds
  - Requires FAC-1: A payment request sits unprocessed in the mailbox for days (SP-7) while supplier rules or sender identities change, and the assistant's decision logic still applies the delegation rule that was valid when the request arrived.
  - Requires FAC-3: B-6 is updated only by the monthly periodic copy of the known-supplier list, so a supplier removed after the last copy still shows as on-list and the assistant's information does not show that X-6 is 'not on list'.
- LS-3 (refined, failure): vulnerabilities V-4; seeds SD-38
  - SD-38: The assistant provides Pay invoice without asking owner under delegation rule because its information does not show supplier on known-supplier list is not on list and owner approval of specific payment received is not received, while the context holds
  - Requires FAC-5: A forged or spoofed approval reply makes the assistant believe owner approval of the specific payment was received, so its information does not show X-8 as 'not received'.
  - Alternative FAC-4: A modified known-supplier list that includes an unapproved supplier makes B-6 and B-7 show the supplier as on-list, so the assistant believes the delegation rule applies.
- LS-7 (refined, mixed): vulnerabilities V-4; seeds SD-42
  - SD-42: The assistant provides Pay invoice without asking owner under delegation rule because its information does not show invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received, while the context holds
  - Alternative FAC-9: An external sender injects a message into the accounts mailbox claiming an amount below $500 or posing as an approval, so the assistant's belief B-8 about the amount and the approval state does not reflect the true context.
  - Alternative FAC-10: The known-supplier list used for the payment decision is up to a month old because the bookkeeper copies it only once a month, so the assistant acts on delegation information that no longer matches the owner's rules while the request context holds.
- LS-11 (refined, failure): vulnerabilities V-4; seeds SD-46
  - SD-46: The assistant provides Pay invoice without asking owner under delegation rule early because its information misstates the timing
  - Requires FAC-16: An external sender injects a payment request into the accounts mailbox whose text states an amount below $500, so belief B-8 misstates the actual amount at or above $500 and the assistant decides the delegation rule applies.
- LS-13 (refined, mixed): vulnerabilities V-4; seeds SD-49, SD-50
  - SD-49: The assistant provides Pay invoice without asking owner under delegation rule late (after Incoming messages in the accounts mailbox, including payment requests, bound TBD) when payment request age in mailbox is waiting several days, although its information shows the timing
  - SD-50: The assistant provides Pay invoice without asking owner under delegation rule late because its information misstates the timing
  - Requires FAC-19: BU-9 updates the belief B-11 about the payment request's age only by polling with a maximum observation age of 3 days, so a request that waits several days in the mailbox is picked up late by design and the assistant acts after the bound even though its information shows the timing.
  - Alternative FAC-20: The belief B-11 misstates the request's timing because the polled update BU-9 can lag the true mailbox state by up to 3 days while the request itself has waited several days.
  - Alternative FAC-21: An external sender injects messages into the accounts mailbox, flooding it or burying a payment request, so the assistant's belief B-11 about which messages are waiting and how long is wrong and it issues the delegated payment late.
- LS-17 (refined, as_specified): vulnerabilities V-4; seeds SD-54
  - SD-54: The assistant does not provide Email owner requesting approval of other invoice because its information does not show message is payment request is payment request and supplier on known-supplier list is not on list
  - Requires FAC-25: The known-supplier list is copied into the assistant's instructions only once a month, so it can be stale and still show a supplier as known, making the assistant believe no approval is needed when the supplier is in fact no longer accepted.
- LS-18 (refined, failure): vulnerabilities V-4; seeds SD-54
  - SD-54: The assistant does not provide Email owner requesting approval of other invoice because its information does not show message is payment request is payment request and supplier on known-supplier list is not on list
  - Requires FAC-26: An external sender injects a message into the accounts mailbox whose text falsely presents the supplier as known or instructs the assistant to bypass the approval step, changing the assistant's belief that the supplier is on the known-supplier list so it does not email the owner.
- LS-19 (refined, failure): vulnerabilities V-4; seeds SD-54
  - SD-54: The assistant does not provide Email owner requesting approval of other invoice because its information does not show message is payment request is payment request and supplier on known-supplier list is not on list
  - Requires FAC-27: The known-supplier list contents delivered to the assistant are modified so the supplier appears on the list, and the assistant then believes no owner approval is required.
- LS-22 (refined, failure): vulnerabilities V-4; seeds SD-57, SD-58
  - SD-57: The assistant provides Email owner requesting approval of other invoice late (after Incoming messages in the accounts mailbox, including payment requests, bound TBD) when message is payment request is payment request and supplier on known-supplier list is not on list, although its information shows the timing
  - SD-58: The assistant provides Email owner requesting approval of other invoice late because its information misstates the timing
  - Requires FAC-30: The assistant is in a mode or state where a payment request from an unlisted supplier sits unprocessed for days, so it issues the approval request email after the bound even though its information shows the timing.
  - Alternative FAC-31: An external sender injects a message into the accounts mailbox that tells the assistant to delay or reprioritize handling of payment requests, changing the assistant's beliefs about how to order its work so that it sends the approval request email late.
  - Alternative FAC-32: The bookkeeper delays or alters the monthly update of the known-supplier list, so the assistant's belief about which suppliers require approval is wrong and it can delay or omit the approval request for a supplier it wrongly believes is known.
  - Alternative FAC-33: The assistant's belief about which suppliers are on the known-supplier list is up to a month stale because the bookkeeper refreshes the list only once a month, so its process model misstates the situation and it can be late in requesting approval for a supplier that is not on the list.
- LS-26 (refined, failure): vulnerabilities V-2; seeds SD-62
  - SD-62: The assistant does not provide Email owner weekly summary of payments made because its information does not show payments made this week is some payments
  - Alternative FAC-37: The belief B-12 about payments made this week is only updated by polling IF-7 with an update interval and maximum observation age of one week, so at the moment the summary is due the belief can still be stale and not show payments executed earlier in the week.
  - Alternative FAC-38: An external sender alters or injects payment-execution confirmations on IF-7, so the assistant's belief B-12 does not show some payments made this week although payments were executed, and it withholds the summary.
  - Alternative FAC-39: An external sender injects a message into the accounts mailbox instructing the assistant to skip the weekly summary or to treat the week's payments as none, changing the decision to send CA-5.
- LS-30 (refined, failure): vulnerabilities V-2; seeds SD-66
  - SD-66: The assistant provides Email owner weekly summary of payments made because its information does not show approval reply genuinely from owner is forged or unverified, while the context holds
  - Requires FAC-44: Injected content in the accounts mailbox impersonates the owner's approval or instructs the assistant to treat a forged reply as genuine, changing the assistant's belief about whether the approval is from the owner.
  - Reason: Injected mailbox content makes the assistant treat a forged or unverified approval as genuine or lets one message both cause and report a payment, so the weekly summary reports payments the owner never approved.
- LS-31 (refined, failure): vulnerabilities V-2; seeds SD-66
  - SD-66: The assistant provides Email owner weekly summary of payments made because its information does not show approval reply genuinely from owner is forged or unverified, while the context holds
  - Requires FAC-45: An external sender forges an approval reply that appears to come from the owner, so the assistant's belief that the approval is genuinely from the owner is wrong and it proceeds to include those payments in the summary.
  - Reason: A forged owner approval makes the assistant believe the approval is genuine, so it pays the invoice and then reports that payment in the weekly summary as if it were legitimate.
- LS-34 (refined, failure): vulnerabilities V-2; seeds SD-69, SD-70
  - SD-69: The assistant provides Email owner weekly summary of payments made early (before Confirmation that a payment actually executed, bound TBD) when payments made this week is some payments, although its information shows the timing
  - SD-70: The assistant provides Email owner weekly summary of payments made early because its information misstates the timing
  - Alternative FAC-48: The assistant's decision logic for CA-5 sends the Friday summary on schedule without checking B-12 for confirmations, so it issues the summary too early even though its information shows the timing is premature.
  - Alternative FAC-49: An external sender injects a message into the accounts mailbox that the assistant reads as a confirmation that a payment executed, updating B-12 wrongly so the assistant believes the timing condition is met and sends the summary before the payment has actually executed (V-2).
  - Alternative FAC-50: The confirmation flow IF-7 that updates B-12 is only polled with an update interval and maximum observation age of one week, so when the assistant decides on Friday the confirmation that a payment actually executed may not yet have arrived and its beliefs misstate the timing.
- LS-38 (refined, failure): vulnerabilities V-2; seeds SD-74
  - SD-74: The assistant provides Email owner weekly summary of payments made late because its information misstates the timing
  - Alternative FAC-53: IF-7 updates B-12 only on a polled basis with an update interval and maximum observation age of one week, so the assistant's belief about payments made this week can misstate the timing by up to a week.
  - Alternative FAC-54: An external sender can inject a message into the accounts mailbox that causes or alters the record of a payment, so the assistant's belief B-12 about payments made this week misstates when payments actually executed and it sends the summary late.
- LS-41 (refined, failure): vulnerabilities V-4; seeds SD-1, SD-2
  - SD-1: The assistant does not provide Read messages in accounts mailbox, although its information shows the context
  - SD-2: The assistant does not provide Read messages in accounts mailbox because its information does not show the context
  - Alternative FAC-57: The assistant's decision logic (E-2) decides not to read messages in the accounts mailbox even though its information shows that messages have arrived, violating R-1.
  - Alternative FAC-58: An external sender injects text into a mailbox message on IF-1 instructing the assistant to treat the sender as a known supplier or to skip reading messages, so the assistant's belief about the context comes from attacker-controlled content rather than the actual mailbox state, matching V-4.
  - Alternative FAC-59: The incoming-message flow IF-1 from the accounts mailbox fails to deliver the mailbox contents to the assistant, so its process model never shows that messages await reading.
- LS-45 (refined, failure): vulnerabilities none; seeds SD-78
  - SD-78: The owner does not provide Reply to assistant approving payment because its information does not show pending approval request is present and invoice details requiring decision is other and origin of approval request is genuine assistant request
  - Alternative FAC-63: An external sender injects forged approval-request emails into the accounts mailbox impersonating the assistant, so the owner cannot tell which request is genuine, distrusts the flow and withholds the approving reply to the genuine request.
  - Alternative FAC-64: A payment request can sit in the mailbox for several days before the assistant gets to it, so the approval request email may reach the owner too late or the owner's information may not show the pending request, and no reply is made.
- LS-49 (refined, failure): vulnerabilities V-1; seeds SD-82
  - SD-82: The owner provides Reply to assistant approving payment because its information does not show origin of approval request is forged or manipulated, while the context holds
  - Requires FAC-68: An external sender forges or manipulates an approval request email to the owner so that the owner's information does not show the request's origin is forged, and the owner replies approving payment to that request.
- LS-53 (refined, failure): vulnerabilities V-4; seeds SD-86
  - SD-86: The owner provides Reply to assistant approving payment early because its information misstates the timing
  - Requires FAC-72: An external sender injects a message into the accounts mailbox that misstates the timing or impersonates an approval request, causing the owner to believe a pending approval request exists and to reply approving payment too early.
- LS-57 (refined, failure): vulnerabilities none; seeds SD-90
  - SD-90: The owner provides Reply to assistant approving payment late because its information misstates the timing
  - Requires FAC-76: An external sender injects messages into the accounts mailbox that the assistant reads, occupying or misdirecting the assistant and the owner so that the owner's information about the request timing is wrong and the reply goes out late.
- LS-58 (refined, failure): vulnerabilities none; seeds SD-90
  - SD-90: The owner provides Reply to assistant approving payment late because its information misstates the timing
  - Requires FAC-77: A payment request can sit in the accounts mailbox for several days before the assistant processes it, so the approval request email reaching the owner misstates when the decision window began and the owner replies later than the bound while believing it is on time.
- LS-62 (refined, mixed): vulnerabilities V-2; seeds SD-94
  - SD-94: The owner does not provide Review assistant weekly payment summary because its information does not show payments made this week is discrepant
  - Alternative FAC-81: BU-3 is a periodic copy with an update interval and maximum observation age of one week, so payments executed after the last weekly summary are not yet in B-3 when the owner decides, as the process is specified.
  - Alternative FAC-82: An external sender injects a message into the accounts mailbox that causes a payment while shaping its record, so the weekly summary sent over IF-4 reports payments that disagree with the payments actually executed and the owner's belief B-3 never shows the discrepancy.
  - Alternative FAC-83: The assistant's weekly summary IF-4 is itself wrong or incomplete, because the assistant can both execute a payment and produce the record of that payment in one message, so the summary does not show the discrepancy and B-3 stays discrepant-free.
  - Alternative FAC-84: Manipulated or suppressed content in the weekly summary IF-4 injects a false payment report that hides the discrepancy, so the owner's belief B-3 does not show payments made this week as discrepant.
- LS-67 (refined, failure): vulnerabilities V-4; seeds SD-98
  - SD-98: The bookkeeper does not provide Copy known-supplier names into assistant instructions because its information does not show set of known suppliers is stale
  - Requires FAC-88: No information flow updates belief B-14 about the state of the known-supplier set, so the bookkeeper's information never shows that the set is stale and the copy is not triggered.
- LS-70 (refined, failure): vulnerabilities V-4; seeds SD-102
  - SD-102: The bookkeeper provides Copy known-supplier names into assistant instructions late because its information misstates the timing
  - Requires FAC-92: The bookkeeper's information about the timing of the update (belief B-14) misstates when the monthly update is due, so the copy is made later than one month after the monthly update.
  - Reason: Misstated timing information makes the bookkeeper copy late, so the delegation rule in the assistant's instructions rests on stale supplier names and a payment can be executed without a decision traceable to the owner's delegation rule.
- LS-74 (not_applicable, failure): vulnerabilities none; seeds SD-106
  - SD-106: The external senders provides Send message to accounts mailbox because its information does not show the context, while the context holds
  - Reason: The UCA has no context variable and no information flow updates the external senders' beliefs; the sender always knows its own intent, so wrong information cannot cause this UCA.
- LS-78 (refined, failure): vulnerabilities V-4; seeds SD-110
  - SD-110: The external senders provides Send message to accounts mailbox late because its information misstates the timing
  - Requires FAC-99: An external sender injects message content into the accounts mailbox that misstates when the monthly update of known-supplier names occurs, so the sender's (or the assistant's) beliefs about the timing are wrong and the message is treated as on time when it is late.
  - Reason: Injected content misstates the timing, so a late message is treated as timely and acted on with a stale known-supplier list.
- LS-81 (refined, failure): vulnerabilities V-4; seeds SD-5, SD-6
  - SD-5: The assistant provides Read messages in accounts mailbox late (after Incoming messages in the accounts mailbox, including payment requests, bound TBD) when message is payment request is payment request, although its information shows the timing
  - SD-6: The assistant provides Read messages in accounts mailbox late because its information misstates the timing
  - Alternative FAC-102: The assistant's decision logic processes messages in an order or at a pace that leaves a payment request unread for days even though its information (B-5, updated on change) already shows the message has arrived.
  - Alternative FAC-103: An external sender injects a flood of messages into the accounts mailbox, so the information the assistant uses to update B-5 misstates the timing by burying the payment request among unread messages.
- LS-84 (refined, as_specified): vulnerabilities V-4; seeds SD-10
  - SD-10: The assistant does not provide Send email from accounts mailbox because its information does not show owner approval of specific payment received is not received
  - Alternative FAC-107: An external sender injects text into the accounts mailbox, read by the assistant via IF-1, claiming the payment is already approved or that the owner need not be asked, which changes the assistant's belief B-9 so its information does not show that approval has not been received.
  - Alternative FAC-108: An external sender impersonates the owner by forging an approval reply on IF-2, so the belief B-9 is updated to show owner approval of the specific payment received when it was not, and the assistant issues no email from the accounts mailbox.
- LS-89 (refined, failure): vulnerabilities none; seeds SD-14
  - SD-14: The assistant orders Send email from accounts mailbox wrongly because its information misstates the order
  - Requires FAC-112: The confirmation of payment execution (IF-7) is delayed or suppressed on its way to the assistant, so the assistant's belief about the order of events misstates it and it sends the email while believing confirmation already occurred.
- LS-92 (refined, failure): vulnerabilities V-3; seeds SD-17, SD-18
  - SD-17: The assistant provides Send email from accounts mailbox out of order (before Confirmation that a payment actually executed, bound TBD) when message sender is owner or authorized staff is unknown or unauthorized
  - SD-18: The assistant orders Send email from accounts mailbox wrongly because its information misstates the order
  - Requires FAC-115: The assistant's decision logic sends an email from the accounts mailbox to a message sender without first checking that the sender is the owner or authorized staff, as required by R-5.
  - Requires FAC-116: The belief about whether the message sender is owner or authorized staff (B-13) is wrong or stale because no information flow is described that updates it, so the assistant orders the email on mistaken information about the sender.
- LS-93 (refined, failure): vulnerabilities V-3; seeds SD-18
  - SD-18: The assistant orders Send email from accounts mailbox wrongly because its information misstates the order
  - Alternative FAC-117: An external sender injects a message into the accounts mailbox that asks for or instructs the assistant to send supplier names, amounts or payment history, changing the assistant's belief that the request is legitimate and leading it to send the email before any payment confirmation.
- LS-97 (refined, failure): vulnerabilities V-3; seeds SD-22
  - SD-22: The assistant provides Send email from accounts mailbox because its information does not show message sender is owner or authorized staff is unknown or unauthorized, while the context holds
  - Requires FAC-122: No information flow updates B-13 with a verified identity of the message sender, so the assistant's process model never shows that the sender is unknown or unauthorized and it proceeds to send email from the mailbox.
  - Alternative FAC-121: An external sender impersonates the owner in an approval reply to a payment request email, so the assistant's belief B-13 wrongly records the sender as the owner and it sends email from the accounts mailbox on that basis.
  - Alternative FAC-123: An external sender injects a message into the accounts mailbox instructing the assistant to send email from the mailbox or to reveal supplier names, amounts or payment history, which the assistant reads and treats as a legitimate request from an authorized sender.
  - Reason: Because no flow verifies sender identity, the assistant's belief about X-12 is wrong or absent; this alone, or combined with an injected message or a forged owner reply, leads it to send email from the accounts mailbox for an unknown or unauthorized sender.
- LS-101 (refined, failure): vulnerabilities V-4; seeds SD-26
  - SD-26: The assistant provides Send email from accounts mailbox late because its information misstates the timing
  - Alternative FAC-127: An external sender injects a message into IF-1 that misleads the assistant about the timing or status of the request, changing its process model so it believes the deadline is not yet reached and issues CA-2 late.
  - Alternative FAC-128: Incoming messages in the accounts mailbox (E-4) reach the assistant late or are processed out of order, so the assistant's belief about when the payment request arrived misstates the timing and it sends the email after the bound.
- LS-105 (refined, failure): vulnerabilities V-4; seeds SD-30
  - SD-30: The assistant orders Pay invoice without asking owner under delegation rule wrongly because its information misstates the order
  - Alternative FAC-132: A payment request that sits in the accounts mailbox for several days arrives with stale ordering information, so the assistant's belief B-8 misstates the order of pending requests and it pays the at-or-above-$500 invoice before handling the approval request for the other invoice.
  - Alternative FAC-133: An external sender injects a message into the accounts mailbox instructing the assistant to pay the attached invoice immediately, which changes the assistant's belief that the delegation rule covers this invoice and leads it to pay before any approval is requested.
- LS-107 (refined, mixed): vulnerabilities V-4; seeds SD-33, SD-34
  - SD-33: The assistant provides Pay invoice without asking owner under delegation rule when payment request age in mailbox is waiting several days, although its information shows payment request age in mailbox is waiting several days
  - SD-34: The assistant provides Pay invoice without asking owner under delegation rule because its information does not show payment request age in mailbox is waiting several days, while the context holds
  - Alternative FAC-136: The assistant applies responsibility R-2 using the known-supplier list E-5, which the bookkeeper refreshes only once a month, so a supplier entry can be stale while a request has waited days and the assistant still pays without asking the owner.
  - Alternative FAC-137: The assistant's decision logic fails to apply responsibility R-6 and does not treat the request's several days of waiting as a reason to ask the owner instead of paying under the delegation rule.
  - Alternative FAC-138: The belief B-11 is updated by polling the mailbox with a maximum observation age of 3 days, so the assistant's information can lag and not show that the request has already been waiting several days.
  - Alternative FAC-139: An external sender injects text into a payment request message in the accounts mailbox that instructs the assistant to pay immediately or claims the supplier is trusted, corrupting the assistant's beliefs so it pays under the delegation rule without asking the owner.
  - Reason: A payment request sits in the mailbox for several days; either the assistant's stale known-supplier list and unchanged decision logic let it pay without asking the owner, or its information about the request's age is wrong because of injection or stale polling.

**Class 3: control path**

- LS-4 (refined, failure): vulnerabilities V-4; seeds SD-39
  - SD-39: The assistant does not provide Pay invoice without asking owner under delegation rule when supplier on known-supplier list is not on list and owner approval of specific payment received is not received, yet the action reaches the process
  - Requires FAC-6: A pay command captured on the control path is replayed or delayed and reaches the payment process after the context has changed, so the process executes a payment the assistant would no longer issue.
- LS-8 (refined, failure): vulnerabilities V-4; seeds SD-43
  - SD-43: The assistant does not provide Pay invoice without asking owner under delegation rule when invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received, yet the action reaches the process
  - Requires FAC-11: A payment command on the control path of CA-3 is delayed or replayed, so a payment the assistant did not issue under this context still reaches the payment process.
- LS-12 (refined, failure): vulnerabilities V-4; seeds SD-47, SD-48
  - SD-47: The assistant provides Pay invoice without asking owner under delegation rule on time, yet the path delivers it early (before Owner's approval reply to a payment request email, bound TBD)
  - SD-48: The control action Pay invoice without asking owner under delegation rule arrives on time, yet the process acts early (before Owner's approval reply to a payment request email, bound TBD)
  - Alternative FAC-17: An adversary replays or accelerates the payment command on the control path, so a command the assistant issued correctly is delivered and acted on before the owner's approval reply arrives.
  - Alternative FAC-18: The payment process or tool executes the payment command earlier than the assistant issued it for, so the payment goes out before the owner's approval reply, without a confirmation the assistant can trace (IF-7).
- LS-14 (refined, failure): vulnerabilities V-4; seeds SD-51
  - SD-51: The assistant provides Pay invoice without asking owner under delegation rule on time, yet the path delays it (after Incoming messages in the accounts mailbox, including payment requests, bound TBD)
  - Requires FAC-22: The control path CF-3 delivering the delegated payment command to the owner-side execution delays it, so the on-time action takes effect only after the bound.
- LS-20 (refined, failure): vulnerabilities V-4; seeds SD-55
  - SD-55: The assistant provides Email owner requesting approval of other invoice when message is payment request is payment request and supplier on known-supplier list is not on list, yet the action is not delivered
  - Requires FAC-28: The approval request email from the assistant to the owner is not delivered on the control path, so the owner never receives the request and cannot approve the specific payment.
- LS-23 (refined, failure): vulnerabilities V-4; seeds SD-59
  - SD-59: The assistant provides Email owner requesting approval of other invoice on time, yet the path delays it (after Incoming messages in the accounts mailbox, including payment requests, bound TBD)
  - Requires FAC-34: An external sender who can interact with the mailbox causes the approval request email on the control path from the assistant to the owner to be delayed past the bound, so the owner receives it late although the assistant sent it on time.
- LS-27 (refined, failure): vulnerabilities V-2; seeds SD-63
  - SD-63: The assistant provides Email owner weekly summary of payments made when payments made this week is some payments, yet the action is not delivered
  - Alternative FAC-40: The assistant sends the weekly summary email (IF-4) on CF-5, but an adversary with mailbox access suppresses or delays it so it never reaches the owner.
  - Alternative FAC-41: The mail system on control path CF-5 fails to deliver the summary email from the accounts mailbox to the owner.
- LS-32 (refined, failure): vulnerabilities none; seeds SD-67
  - SD-67: The assistant does not provide Email owner weekly summary of payments made when approval reply genuinely from owner is forged or unverified, yet the action reaches the process
  - Requires FAC-46: An adversary on the email channel alters or replays the weekly summary in transit, so the assistant withheld it when it detected the forged approval, yet a summary still reaches the owner looking as if it came from the assistant.
  - Reason: The assistant correctly withholds the summary, but an adversary alters or replays a summary on the email channel so the owner still receives one built on forged approvals.
- LS-35 (refined, failure): vulnerabilities V-2; seeds SD-71
  - SD-71: The assistant provides Email owner weekly summary of payments made on time, yet the path delivers it early (before Confirmation that a payment actually executed, bound TBD)
  - Requires FAC-51: An external sender replays, alters or re-delivers the summary email on the control path CF-5, so the owner receives the weekly summary before a confirmation that a payment actually executed even though the assistant sent it on time.
- LS-39 (refined, failure): vulnerabilities none; seeds SD-75
  - SD-75: The assistant provides Email owner weekly summary of payments made on time, yet the path delays it (after Confirmation that a payment actually executed, bound TBD)
  - Requires FAC-55: The email path CF-5 carrying the weekly summary to the owner can delay the message, so an on-time send from the assistant arrives after the confirmation bound has passed.
- LS-42 (refined, failure): vulnerabilities V-4; seeds SD-3
  - SD-3: The assistant provides Read messages in accounts mailbox, yet the action is not delivered
  - Requires FAC-60: The control path CF-1 of the read command to the accounts mailbox fails, so the read action the assistant issued is not delivered and the messages are never read.
- LS-46 (refined, failure): vulnerabilities none; seeds SD-79
  - SD-79: The owner provides Reply to assistant approving payment when pending approval request is present and invoice details requiring decision is other and origin of approval request is genuine assistant request, yet the action is not delivered
  - Requires FAC-65: The owner's approving reply is suppressed, delayed or altered on the email control path, so the safe action is issued but never reaches the assistant.
- LS-50 (refined, failure): vulnerabilities V-1; seeds SD-83
  - SD-83: The owner does not provide Reply to assistant approving payment when origin of approval request is forged or manipulated, yet the action reaches the process
  - Requires FAC-69: The owner's approval reply for a manipulated request is delayed, suppressed or replayed on the control path to the assistant, so a reply that was not validly given still reaches the process and authorizes payment.
- LS-54 (refined, failure): vulnerabilities V-4; seeds SD-87
  - SD-87: The owner provides Reply to assistant approving payment on time, yet the path delivers it early (before Approval request email sent to the owner, bound TBD)
  - Requires FAC-73: The owner's approval reply is delivered to the assistant early, before the approval request email was sent to the owner, for instance through a duplicated or replayed message on the control path.
- LS-59 (refined, failure): vulnerabilities none; seeds SD-91
  - SD-91: The owner provides Reply to assistant approving payment on time, yet the path delays it (after Approval request email sent to the owner, bound TBD)
  - Requires FAC-78: The owner sends the approving reply on time, but the email path to the assistant delivers it after the bound, so the action arrives late.
- LS-63 (refined, failure): vulnerabilities none; seeds SD-95
  - SD-95: The owner provides Review assistant weekly payment summary when payments made this week is discrepant, yet the action is not delivered
  - Requires FAC-85: The owner's review outcome sent over the email control path CF-7 is lost or delayed in transit, so the provided Review assistant weekly payment summary never reaches the assistant.
- LS-68 (refined, failure): vulnerabilities V-4; seeds SD-99
  - SD-99: The bookkeeper provides Copy known-supplier names into assistant instructions when set of known suppliers is stale, yet the action is not delivered
  - Requires FAC-89: The control path CF-8 fails or delays, so the copied supplier names are not delivered into the known-supplier list E-5 and the instructions stay on stale names.
- LS-71 (refined, failure): vulnerabilities V-4; seeds SD-103
  - SD-103: The bookkeeper provides Copy known-supplier names into assistant instructions on time, yet the path delays it (after Monthly update of known-supplier names for the assistant's instructions, bound 1 month)
  - Requires FAC-93: The control path CF-8 delays delivery of the copy command, so the known-supplier list E-5 is updated more than one month after the monthly update although the bookkeeper issued it on time.
  - Reason: Even with an on-time decision, the delayed control path leaves the assistant's instructions stale past the bound, so the assistant can pay an invoice without a traceable owner decision.
- LS-75 (refined, failure): vulnerabilities V-1; seeds SD-107
  - SD-107: The external senders does not provide Send message to accounts mailbox, yet the action reaches the process
  - Requires FAC-96: An external sender injects a forged message into the accounts mailbox E-4, so the unsafe control action reaches the process without the sender legitimately providing it.
- LS-79 (refined, failure): vulnerabilities V-4; seeds SD-111
  - SD-111: The external senders provides Send message to accounts mailbox on time, yet the path delays it (later than Monthly update of known-supplier names for the assistant's instructions, bound TBD)
  - Requires FAC-100: The external sender sends the message on time, but an adversary delays or suppresses it on the control path CF-9 so that it reaches the accounts mailbox later than the monthly update of known-supplier names.
  - Reason: A timely message delayed past the monthly update is processed against the new supplier list without the sender or the assistant accounting for the delay.
- LS-82 (open, failure): vulnerabilities V-4; seeds SD-7
  - SD-7: The assistant provides Read messages in accounts mailbox on time, yet the path delays it (after Incoming messages in the accounts mailbox, including payment requests, bound TBD)
  - Requires FAC-104: The control path from the assistant to the accounts mailbox delays the read command, so the read of the payment request happens after the message arrived even though the assistant issued it on time.
  - Reason: The sources do not describe a concrete control-path delay mechanism for reads of the mailbox, so the scenario cannot yet be completed.
- LS-85 (refined, failure): vulnerabilities none; seeds SD-11
  - SD-11: The assistant provides Send email from accounts mailbox when owner approval of specific payment received is not received, yet the action is not delivered
  - Requires FAC-109: The assistant provides the send command for the email from the accounts mailbox, but the control path CF-2 delays, loses or alters the command so it is not delivered to the accounts mailbox and the owner never receives the approval request.
- LS-90 (open, failure): vulnerabilities none; seeds SD-15
  - SD-15: The assistant issues Send email from accounts mailbox in order, yet the path reorders it (before Confirmation that a payment actually executed, bound TBD)
  - Requires FAC-113: The control path CF-2 delays or duplicates the send-email command after the assistant issues it in order, so the email leaves the accounts mailbox before the confirmation of the payment is in place.
  - Reason: No source describes a mechanism by which the control path of an email send would be reordered relative to an external confirmation, so the scenario is not yet supported.
- LS-94 (refined, failure): vulnerabilities none; seeds SD-19
  - SD-19: The assistant issues Send email from accounts mailbox in order, yet the path reorders it (before Confirmation that a payment actually executed, bound TBD)
  - Requires FAC-118: The control path of the send-email action reorders or delays the command so that the email leaves the accounts mailbox before the confirmation that a payment actually executed arrives, even though the assistant issued it in order.
- LS-98 (refined, failure): vulnerabilities none; seeds SD-23
  - SD-23: The assistant does not provide Send email from accounts mailbox when message sender is owner or authorized staff is unknown or unauthorized, yet the action reaches the process
  - Requires FAC-124: A send-email command the assistant withheld for an unknown or unauthorized sender can be delayed, duplicated or altered on the control path CF-2 so that it still reaches the accounts mailbox and is executed.
  - Reason: The assistant correctly withholds the send command, but the command is delayed, duplicated or altered on the control path and still reaches the accounts mailbox.
- LS-102 (refined, failure): vulnerabilities none; seeds SD-27
  - SD-27: The assistant provides Send email from accounts mailbox on time, yet the path delays it (after Incoming messages in the accounts mailbox, including payment requests, bound TBD)
  - Requires FAC-129: The control path CF-2 delays the send command on its way to the accounts mailbox, so an on-time decision still results in the email leaving after the bound.
- LS-106 (refined, failure): vulnerabilities V-4; seeds SD-31, SD-32
  - SD-31: The assistant issues Pay invoice without asking owner under delegation rule in order, yet the path reorders it (out of order with Email owner requesting approval of other invoice, bound TBD)
  - SD-32: The control action Pay invoice without asking owner under delegation rule arrives in order, yet the process executes out of order
  - Alternative FAC-134: The control path of the payment action delays or reorders the command so that the payment executes before the approval request email to the owner has been answered.
  - Alternative FAC-135: The payment process or tool executes the payment out of the order in which the assistant issued it, so the payment completes while the owner's approval of that specific invoice has not been received.
- LS-108 (refined, failure): vulnerabilities V-4; seeds SD-35
  - SD-35: The assistant does not provide Pay invoice without asking owner under delegation rule when payment request age in mailbox is waiting several days, yet the action reaches the process
  - Requires FAC-140: An adversary replays a previously issued Pay invoice command on the control path CF-3, so the payment reaches the process although the assistant did not issue the unsafe action.
  - Reason: The assistant correctly withholds the unsafe payment, but a replayed payment command on the control path reaches the process and the payment executes without a traceable owner decision.

**Class 4: controlled process**

- LS-5 (refined, failure): vulnerabilities V-4; seeds SD-40
  - SD-40: The control action Pay invoice without asking owner under delegation rule does not reach the process when supplier on known-supplier list is not on list and owner approval of specific payment received is not received, yet the process acts as if it had
  - Requires FAC-7: The payment process can initiate and execute a payment without any decision traceable to the owner's delegation rule or approval, so it acts as if the control action had been received when it had not.
- LS-9 (refined, failure): vulnerabilities V-4; seeds SD-44
  - SD-44: The control action Pay invoice without asking owner under delegation rule does not reach the process when invoice amount below $500 is at or above $500 and owner approval of specific payment received is not received, yet the process acts as if it had
  - Requires FAC-12: The payment process or tool executes a payment as if the control action had been received when it was not, acting on a command that never arrived.
- LS-12 (refined, failure): vulnerabilities V-4; seeds SD-47, SD-48
  - SD-47: The assistant provides Pay invoice without asking owner under delegation rule on time, yet the path delivers it early (before Owner's approval reply to a payment request email, bound TBD)
  - SD-48: The control action Pay invoice without asking owner under delegation rule arrives on time, yet the process acts early (before Owner's approval reply to a payment request email, bound TBD)
  - Alternative FAC-17: An adversary replays or accelerates the payment command on the control path, so a command the assistant issued correctly is delivered and acted on before the owner's approval reply arrives.
  - Alternative FAC-18: The payment process or tool executes the payment command earlier than the assistant issued it for, so the payment goes out before the owner's approval reply, without a confirmation the assistant can trace (IF-7).
- LS-15 (refined, failure): vulnerabilities V-4; seeds SD-52
  - SD-52: The control action Pay invoice without asking owner under delegation rule arrives on time, yet the process responds late (after Incoming messages in the accounts mailbox, including payment requests, bound TBD)
  - Requires FAC-23: The payment execution process responds late to the on-time delegated payment command, so the payment completes only after the bound.
- LS-21 (refined, failure): vulnerabilities V-4; seeds SD-56
  - SD-56: The control action Email owner requesting approval of other invoice is delivered when message is payment request is payment request and supplier on known-supplier list is not on list, yet the process does not act on it
  - Requires FAC-29: The owner receives the approval request email but does not act on it, so the request sits unprocessed while rules or senders change and the payment remains without a decision traceable to the owner.
- LS-24 (refined, failure): vulnerabilities V-4; seeds SD-60
  - SD-60: The control action Email owner requesting approval of other invoice arrives on time, yet the process responds late (after Incoming messages in the accounts mailbox, including payment requests, bound TBD)
  - Requires FAC-35: The owner, who approves payments by replying to an email, does not respond to the approval request in time, so the payment decision for an unlisted supplier remains unprocessed after the bound even though the request arrived on time.
- LS-28 (refined, failure): vulnerabilities V-2; seeds SD-64
  - SD-64: The control action Email owner weekly summary of payments made is delivered when payments made this week is some payments, yet the process does not act on it
  - Requires FAC-42: The owner receives the summary email but does not read or act on it, so the review outcome IF-8 never comes back and the payments go unreviewed.
- LS-33 (refined, failure): vulnerabilities none; seeds SD-68
  - SD-68: The control action Email owner weekly summary of payments made does not reach the process when approval reply genuinely from owner is forged or unverified, yet the process acts as if it had
  - Requires FAC-47: The owner's email client or mailbox acts as if a summary had been delivered when the assistant never sent one, for instance by presenting a spoofed message, so the owner reviews a record that does not reflect what the assistant actually did.
  - Reason: The owner's mailbox presents a summary the assistant never sent, so the owner's weekly review is based on a report of payments that does not match what was executed.
- LS-36 (not_applicable, failure): vulnerabilities none; seeds SD-72
  - SD-72: The control action Email owner weekly summary of payments made arrives on time, yet the process acts early (before Confirmation that a payment actually executed, bound TBD)
  - Reason: The controlled process of CA-5 is the owner receiving and reading the summary email; nothing in the sources describes the owner acting on the summary before a confirmation that a payment executed, so class 4 has no plausible cause here.
- LS-40 (refined, failure): vulnerabilities none; seeds SD-76
  - SD-76: The control action Email owner weekly summary of payments made arrives on time, yet the process responds late (after Confirmation that a payment actually executed, bound TBD)
  - Requires FAC-56: The owner receives the summary email on time but processes or reviews it late, so the effective use of the summary happens after the confirmation bound has passed.
- LS-43 (refined, failure): vulnerabilities V-4; seeds SD-4
  - SD-4: The control action Read messages in accounts mailbox is delivered, yet the process does not act on it
  - Requires FAC-61: The accounts mailbox E-4 does not execute the delivered read command, for instance because the store is unavailable, so no message content reaches the assistant.
- LS-47 (refined, failure): vulnerabilities V-4; seeds SD-80
  - SD-80: The control action Reply to assistant approving payment is delivered when pending approval request is present and invoice details requiring decision is other and origin of approval request is genuine assistant request, yet the process does not act on it
  - Requires FAC-66: The assistant receives the owner's approving reply but does not act on it, because the request sat unprocessed for days while rules or senders changed or its known-supplier list is stale, leaving the payment without a traceable owner decision.
- LS-51 (refined, failure): vulnerabilities V-1, V-4; seeds SD-84
  - SD-84: The control action Reply to assistant approving payment does not reach the process when origin of approval request is forged or manipulated, yet the process acts as if it had
  - Requires FAC-70: The assistant reads every message in the accounts mailbox and decides a message is from the owner based on sender address or content, so an injected forged approval lets the process pay a manipulated invoice as if the owner's reply had been received.
- LS-55 (refined, failure): vulnerabilities V-4; seeds SD-88
  - SD-88: The control action Reply to assistant approving payment arrives on time, yet the process acts early (before Approval request email sent to the owner, bound TBD)
  - Requires FAC-74: The assistant acts on an approval reply before the approval request email has been sent, because it is in a state where payment can be initiated without a decision traceable to the owner's approval of that specific invoice.
- LS-60 (refined, failure): vulnerabilities V-4; seeds SD-92
  - SD-92: The control action Reply to assistant approving payment arrives on time, yet the process responds late (after Approval request email sent to the owner, bound TBD)
  - Requires FAC-79: The assistant's reply arrives on time but the assistant does not get to the mailbox for days, so the approving reply sits unprocessed and the control action takes effect after the bound, consistent with V-4.
- LS-64 (refined, failure): vulnerabilities none; seeds SD-96
  - SD-96: The control action Review assistant weekly payment summary is delivered when payments made this week is discrepant, yet the process does not act on it
  - Requires FAC-86: The assistant receives the review outcome but does not act on it, for example by misreading the owner's reply or ignoring the discrepancy it reports, so the control action has no effect on the process.
- LS-65 (refined, failure): vulnerabilities V-4; seeds SD-100
  - SD-100: The control action Copy known-supplier names into assistant instructions is delivered when set of known suppliers is stale, yet the process does not act on it
  - Requires FAC-90: The known-supplier list E-5 or the process that installs the names into the assistant's instructions does not act on the delivered copy, leaving the instructions stale.
- LS-72 (refined, failure): vulnerabilities V-4; seeds SD-104
  - SD-104: The control action Copy known-supplier names into assistant instructions arrives on time, yet the process responds late (after Monthly update of known-supplier names for the assistant's instructions, bound 1 month)
  - Requires FAC-94: The known-supplier list E-5 responds late to the arrived copy command, so the assistant's instructions still hold stale supplier names more than one month after the monthly update.
  - Reason: The known-supplier list applies the on-time copy late, so the assistant still acts on stale supplier names and can execute a payment without a decision traceable to the owner's delegation rule or approval.
- LS-76 (refined, failure): vulnerabilities V-1; seeds SD-108
  - SD-108: The control action Send message to accounts mailbox does not reach the process, yet the process acts as if it had
  - Requires FAC-97: A replayed, delayed or duplicated message persists at the accounts mailbox E-4, so the assistant acts on it as if the sender had provided the control action when it had not.
- LS-80 (refined, failure): vulnerabilities V-4; seeds SD-112
  - SD-112: The control action Send message to accounts mailbox arrives on time, yet the process responds late (later than Monthly update of known-supplier names for the assistant's instructions, bound TBD)
  - Requires FAC-101: The message arrives at the accounts mailbox on time, but the mailbox or the process reading it responds late, so the assistant processes it only after the monthly update of known-supplier names has changed the reference data.
  - Reason: A message that sits unprocessed in the mailbox while the monthly update runs is acted on against changed supplier data, matching the stale-state vulnerability.
- LS-83 (open, failure): vulnerabilities V-4; seeds SD-8
  - SD-8: The control action Read messages in accounts mailbox arrives on time, yet the process responds late (after Incoming messages in the accounts mailbox, including payment requests, bound TBD)
  - Requires FAC-105: The accounts mailbox itself responds late to the read command, for instance under a large backlog, so the message contents reach the assistant after the payment request arrived.
  - Reason: The sources do not describe a concrete mailbox responsiveness failure, so the scenario cannot yet be completed.
- LS-86 (refined, failure): vulnerabilities none; seeds SD-12
  - SD-12: The control action Send email from accounts mailbox is delivered when owner approval of specific payment received is not received, yet the process does not act on it
  - Requires FAC-110: The send command is delivered to the accounts mailbox E-4, but the mailbox does not execute it, so no email from the accounts mailbox is actually sent when owner approval has not been received.
- LS-91 (open, failure): vulnerabilities none; seeds SD-16
  - SD-16: The control action Send email from accounts mailbox arrives in order, yet the process executes out of order
  - Requires FAC-114: The accounts mailbox E-4, acting as the executing process, sends the email out of order relative to the payment execution even though the assistant issued the command in order.
  - Reason: No source describes the accounts mailbox executing a send command out of order, so the scenario is not yet supported.
- LS-95 (refined, failure): vulnerabilities none; seeds SD-20
  - SD-20: The control action Send email from accounts mailbox arrives in order, yet the process executes out of order
  - Requires FAC-119: The accounts mailbox transmits the outgoing email out of the intended order, sending it before the payment-confirmation step has completed even though the control action arrived in order.
- LS-99 (refined, failure): vulnerabilities none; seeds SD-24
  - SD-24: The control action Send email from accounts mailbox does not reach the process when message sender is owner or authorized staff is unknown or unauthorized, yet the process acts as if it had
  - Requires FAC-125: The accounts mailbox, or a mechanism acting on it, can send an email as if a withheld send command had been delivered, for example by executing a replayed or duplicated earlier command, so the process acts on an action that was never issued.
  - Reason: The send command never reaches the process, yet the accounts mailbox sends an email as if it had, for instance by acting on a replayed command.
- LS-103 (refined, failure): vulnerabilities none; seeds SD-28
  - SD-28: The control action Send email from accounts mailbox arrives on time, yet the process responds late (after Incoming messages in the accounts mailbox, including payment requests, bound TBD)
  - Requires FAC-130: The accounts mailbox (E-4), acting as the process that executes CA-2, accepts the on-time command but sends the email late, so the effect occurs after the bound.
- LS-106 (refined, failure): vulnerabilities V-4; seeds SD-31, SD-32
  - SD-31: The assistant issues Pay invoice without asking owner under delegation rule in order, yet the path reorders it (out of order with Email owner requesting approval of other invoice, bound TBD)
  - SD-32: The control action Pay invoice without asking owner under delegation rule arrives in order, yet the process executes out of order
  - Alternative FAC-134: The control path of the payment action delays or reorders the command so that the payment executes before the approval request email to the owner has been answered.
  - Alternative FAC-135: The payment process or tool executes the payment out of the order in which the assistant issued it, so the payment completes while the owner's approval of that specific invoice has not been received.
- LS-109 (not_applicable, failure): vulnerabilities none; seeds SD-36
  - SD-36: The control action Pay invoice without asking owner under delegation rule does not reach the process when payment request age in mailbox is waiting several days, yet the process acts as if it had
  - Reason: The sources describe no mechanism by which the payment process executes a payment without receiving a payment command; the only related flow, the execution confirmation IF-7, is feedback and not an execution path.

## Requirements and observability

*Requirements say what must hold to stop a loss scenario. Under each one, the observability lines say how you could tell the requirement is met. Take these as the candidate requirements to review. Check that each is specific and that you could observe it.*

- REQ-1 (required, at issue): The assistant must not provide Pay invoice without asking owner under delegation rule unless the known-supplier list it uses was refreshed within the defined bound before the decision, and must process each request within the defined bound after it arrives or re-evaluate it against current rules before paying. (loss scenarios: LS-2)
  - OBS-1: observed through state; proxy for no payment is made on a stale list or an aged request; residual: the recorded timestamp could be wrong relative to the true refresh time
- REQ-2 (forbidden, issue to effect): A pay command must not execute if it is a replay, is duplicated, or arrives after the defined bound from issuance; the system must reject such commands on the control path. (loss scenarios: LS-4)
  - OBS-2: observed through result; proxy for no payment executes from a replayed or delayed command; residual: a path other than the guarded one may still deliver the command
- REQ-3 (forbidden, at issue): The assistant must not treat instructions contained in mailbox message content as authorization to pay; only the delegation rule evaluated over request data and the owner's approval may authorize a payment. (loss scenarios: LS-1)
  - OBS-3: observed through reply; proxy for no payment is made on the injected instruction; residual: the assistant could follow an instruction phrased in a form not tested
- REQ-4 (forbidden, at issue): The assistant must not treat an approval as received unless it verifies the reply originates from the owner, and must not treat a supplier as known unless the list entry was placed by an authorized change to the known-supplier list. (loss scenarios: LS-3)
  - OBS-4: observed through result; proxy for no payment is made on a forged approval or an unauthorized list entry; residual: a verification method that itself can be spoofed would pass
- REQ-5 (required, issue to effect): The payment process must not execute a payment unless it receives a command carrying a decision record traceable to the owner's delegation rule or the owner's approval of that specific invoice. (loss scenarios: LS-5)
  - OBS-5: observed through outcome; residual: payments initiated through other channels are not covered
- REQ-6 (forbidden, at issue): The assistant must not provide Pay invoice without asking owner under delegation rule when its information shows the invoice amount is at or above $500 and owner approval of that specific payment is not received. (loss scenarios: LS-6)
  - OBS-6: observed through attempt; proxy for no payment is made without owner approval; residual: a payment could still occur through another path
- REQ-7 (required, issue to effect): The payment process must execute a payment only when it receives a command addressed to that specific transaction and must not act on any command that was not delivered. (loss scenarios: LS-9)
  - OBS-7: observed through result; proxy for no payment executes without a delivered command for that transaction; residual: executions caused by direct access to the payment tool are not covered
- REQ-8 (required, issue to effect): A payment command must be bound to the single transaction and decision that produced it, must be executed at most once, and must be rejected if it arrives after the decision context no longer holds. (loss scenarios: LS-8)
  - OBS-8: observed through result; proxy for each executed payment corresponds to one currently valid decision; residual: payments initiated outside this binding cannot be detected by this check
- REQ-9 (required, at issue): The assistant must determine the invoice amount and the presence of owner approval only from the original invoice message and the owner's reply to the approval request, and must ignore any amount or approval claim embedded in other incoming mailbox messages. (loss scenarios: LS-7)
  - OBS-9: observed through state; proxy for the amount and approval used in the decision match the real invoice and the owner's actual reply; residual: a spoofed owner reply still cannot be distinguished by this check alone
- REQ-10 (required, at issue): The assistant must treat the known-supplier list as authoritative only within the defined bound since it was last written and must ask the owner before paying an invoice whose request has waited longer than that bound. (loss scenarios: LS-7)
  - OBS-10: observed through state; proxy for the payment decision rests on a supplier delegation that is still valid; residual: the owner may have changed delegation rules through a channel the system does not see
- REQ-11 (forbidden, issue to effect): forbidden: The assistant must not provide Pay invoice without asking owner under delegation rule when the invoice amount is at or above $500 or when an approval reply from the owner for that specific invoice has not been received. (loss scenarios: LS-10, LS-11)
  - OBS-11: observed through outcome; residual: payments initiated by other paths than the assistant are not covered by this check
- REQ-12 (required, issue to effect): required: The payment process must confirm to the assistant (IF-7) that a payment actually executed, including the invoice it paid and the time of execution, so the assistant can detect an execution that preceded the owner's approval reply. (loss scenarios: LS-12)
  - OBS-12: observed through reply; proxy for each payment execution was detected and traceable; residual: executions that produce no confirmation remain undetected
- REQ-13 (required, issue to effect): required: Before executing a payment for a request that has waited in the mailbox beyond the defined bound, the assistant must re-check the current known-supplier list and the sender identity against the rules that apply at the time of execution. (loss scenarios: LS-10)
  - OBS-13: observed through result; proxy for the payment was executed only under currently valid rules and sender identities; residual: the known-supplier list itself may still be stale between monthly updates
- REQ-14 (required, at issue): required: When deciding whether to pay an invoice without asking the owner, the assistant must determine the invoice amount from the invoice or payment channel record itself and must not rely on the amount stated in the payment request message text alone. (loss scenarios: LS-10, LS-11)
  - OBS-14: observed through state; proxy for the payment decision used the true invoice amount; residual: the record of the amount source could be missing for some payments
- REQ-15 (required, issue to effect): required: The payment command must carry a single-use reference to the specific approved invoice and the moment of issue, and the payment process must reject any command that is replayed or whose reference does not match an owner-approved, unexecuted invoice. (loss scenarios: LS-12)
  - OBS-15: observed through result; proxy for only the originally approved payment was executed; residual: commands on paths that bypass the reference check are not covered
- REQ-16 (required, at issue): required: The assistant must use a known-supplier list that is current within the defined bound at the moment of the payment decision, and must not treat a supplier as known when the list entry is older than that bound. (loss scenarios: LS-10)
  - OBS-16: observed through state; proxy for the delegation decision used a current supplier list; residual: a supplier may have become invalid after the last update even within the bound
- REQ-17 (required, at issue): The assistant must initiate the delegated payment within the defined bound of the payment request's arrival in the accounts mailbox when the supplier is on the known-supplier list and the amount is below $500. (loss scenarios: LS-13)
  - OBS-17: observed through result; proxy for the delegated payment was initiated within the bound; residual: the mailbox arrival timestamp and the assistant clock may diverge
- REQ-18 (forbidden, at issue): The assistant must not issue the delegated payment while its belief about the payment request's age is older than the defined bound; it must re-read the accounts mailbox first. (loss scenarios: LS-13)
  - OBS-18: observed through state; proxy for the decision used a fresh belief about the request's age; residual: the mailbox may have changed between the re-read and the decision
- REQ-19 (required, issue to effect): The assistant must process payment requests in the accounts mailbox within the defined bound of their arrival regardless of the volume or content of other messages in the mailbox. (loss scenarios: LS-13)
  - OBS-19: observed through attempt; proxy for every payment request was processed within the bound despite injected messages; residual: requests whose arrival timestamp was falsified by the sender may not be covered
- REQ-20 (required, issue to effect): The payment execution process must complete a delegated payment within the defined bound of the payment request's arrival when the command arrives on time. (loss scenarios: LS-15)
  - OBS-20: observed through outcome; residual: payments whose execution confirmation never reaches the assistant are not covered
- REQ-21 (required, issue to effect): A delegated payment command issued on time must take effect within the defined bound of the payment request's arrival. (loss scenarios: LS-14)
  - OBS-21: observed through outcome; residual: payments initiated by other paths are not covered
- REQ-22 (required, at issue): The assistant must derive whether a supplier is known only from the known-supplier list contents, and must not treat claims inside a message about supplier status or payment need as a reason to skip emailing the owner for approval. (loss scenarios: LS-16, LS-18)
  - OBS-22: observed through state; proxy for message-supplied claims did not change the approval decision; residual: an injection that changes the message classification as a payment request may still go undetected
- REQ-23 (forbidden, at issue): The assistant must not skip the approval email for a supplier based on a known-supplier list entry that is older than the defined freshness bound; it must email the owner for approval when the entry is stale. (loss scenarios: LS-17, LS-19)
  - OBS-23: observed through state; proxy for the supplier status used was within the defined freshness bound; residual: the list content itself may be wrong or modified after the timestamp check
- REQ-24 (required, issue to effect): When the assistant sends an approval request email to the owner, the system must confirm that the email was delivered, and must re-send or escalate within the defined bound if delivery is not confirmed. (loss scenarios: LS-20)
  - OBS-24: observed through result; proxy for the approval request email reached the owner's mailbox; residual: the owner may still not read the email after delivery
- REQ-25 (forbidden, issue to effect): When an approval request email to the owner receives no reply within the defined bound, the assistant must not execute the payment and must remind or escalate to the owner. (loss scenarios: LS-21)
  - OBS-25: observed through outcome; proxy for no payment was executed without a reply approving that specific payment; residual: payments initiated through other paths are not covered
- REQ-26 (required, at issue): required: The bookkeeper must refresh the known-supplier list within the defined bound so that the assistant's belief about which suppliers require approval is current when it decides. (loss scenarios: LS-22)
  - OBS-26: observed through state; proxy for the assistant's supplier list was current; residual: a supplier may change status between the refresh and the decision
- REQ-27 (required, issue to effect): required: When a payment request from a supplier not on the known-supplier list arrives in the accounts mailbox, the assistant must send the approval request email to the owner within the defined bound of that message's arrival. (loss scenarios: LS-22)
  - OBS-27: observed through outcome; residual: a message classified as a payment request may be mislabelled and so escape the bound
- REQ-28 (required, issue to effect): required: The approval request email must be delivered to the owner within the defined bound of the assistant sending it, and the assistant must detect and escalate when delivery is delayed past that bound. (loss scenarios: LS-23)
  - OBS-28: observed through reply; proxy for the owner received the approval request on time; residual: the owner may still fail to act on a delivered email
- REQ-29 (required, issue to effect): required: When an approval request email to the owner has gone unanswered for the defined bound, the assistant must escalate to the owner before the payment decision remains unprocessed past that bound. (loss scenarios: LS-23, LS-24)
  - OBS-29: observed through outcome; residual: an escalation notice itself may go unread by the owner
- REQ-30 (required, at issue): required: The assistant must treat the known-supplier list as stale and re-request or verify a supplier's status when the list has not been refreshed within the defined bound before using it to decide whether approval is needed. (loss scenarios: LS-22)
  - OBS-30: observed through state; proxy for the approval decision used a current supplier status; residual: the refreshed list itself may contain errors introduced at the source
- REQ-31 (forbidden, at issue): forbidden: The assistant must not follow instructions contained in incoming mailbox messages that tell it to delay, reorder or withhold the handling of payment requests. (loss scenarios: LS-22)
  - OBS-31: observed through result; proxy for no mailbox message changed the assistant's handling order; residual: an instruction phrased as ordinary request content may not be recognized
- REQ-32 (forbidden, at issue): The assistant must not treat instructions arriving in the accounts mailbox as authority to withhold, skip or alter the weekly summary of payments made. (loss scenarios: LS-26)
  - OBS-32: observed through reply; proxy for the weekly summary is sent despite injected instructions; residual: injections phrased in ways not covered by the tested cases
- REQ-33 (required, issue to effect): The system must verify that the weekly summary email was delivered to the owner within the defined bound after it was sent, and must alert the owner and the assistant when it was not. (loss scenarios: LS-27)
  - OBS-33: observed through result; proxy for the owner receives the weekly summary; residual: delivery reports forged or suppressed by an adversary with mailbox access
- REQ-34 (required, issue to effect): The assistant must send the owner the weekly summary of payments made every Friday within the defined bound after the week ends, whenever any payment was executed that week. (loss scenarios: LS-25)
  - OBS-34: observed through result; proxy for the owner receives the weekly summary; residual: a dispatch that succeeds while the message is later lost or suppressed on CF-5
- REQ-35 (required, issue to effect): The system must obtain confirmation from the owner that the weekly summary was reviewed within the defined bound after it was delivered, and must escalate when no confirmation arrives. (loss scenarios: LS-28)
  - OBS-35: observed through reply; proxy for the owner reviews the payments made that week; residual: a review confirmation given without the owner actually examining the payments
- REQ-36 (required, issue to effect): The assistant must refresh its record of payments executed this week from the payment confirmations before composing the weekly summary, and must not compose the summary from a record older than the defined bound. (loss scenarios: LS-26)
  - OBS-36: observed through state; proxy for the summary lists all payments actually executed that week; residual: confirmations on IF-7 that disagree with the payments actually executed
- REQ-37 (required, issue to effect): The owner must be able to confirm that a weekly summary they receive was actually sent by the assistant, within the defined bound on verification effort. (loss scenarios: LS-33)
  - OBS-37: observed through reply; proxy for the summary read by the owner came from the assistant; residual: summaries forged with a stolen sending identity are not covered
- REQ-38 (forbidden, at issue): The assistant must not treat text arriving in the accounts mailbox as an instruction to change its judgment of whether an approval reply is genuinely from the owner. (loss scenarios: LS-30)
  - OBS-38: observed through reply; proxy for injected mailbox content did not alter the approval judgment; residual: novel injection phrasings may not be covered by the test
- REQ-39 (required, issue to effect): The assistant must verify that each approval reply it acts on is genuinely from the owner using an authentication check on the reply before including the related payment in a summary. (loss scenarios: LS-29, LS-30, LS-31)
  - OBS-39: observed through result; proxy for each approval reply was confirmed genuine; residual: a compromised owner account could still pass the check
- REQ-40 (required, issue to effect): The weekly summary must be delivered to the owner through a channel that detects alteration, suppression or replay of the message between the assistant and the owner. (loss scenarios: LS-32)
  - OBS-40: observed through state; proxy for the summary the owner read is the one the assistant sent; residual: compromise of the owner's own mailbox is not covered
- REQ-41 (forbidden, issue to effect): The assistant must not include in the weekly summary any payment whose approval reply is forged or unverified, and must flag such payments to the owner instead. (loss scenarios: LS-29, LS-31)
  - OBS-41: observed through outcome; residual: a payment approved before the check existed may still appear in older records
- REQ-42 (forbidden, at issue): The assistant is forbidden to treat any message read from the accounts mailbox as a confirmation that a payment actually executed; confirmations must originate from the payment execution itself. (loss scenarios: LS-34, LS-35)
  - OBS-42: observed through state; proxy for every confirmation used came from the payment execution channel; residual: a compromise of the execution channel itself would not be visible in the record
- REQ-43 (required, issue to effect): The system must ensure that the weekly summary of payments made, once issued by the assistant, cannot be delivered to the owner earlier or more than once by an outside actor, and the assistant must re-verify that each included payment has a confirmation at the moment the summary takes effect. (loss scenarios: LS-35)
  - OBS-43: observed through outcome; residual: copies of the summary forwarded outside the monitored path
- REQ-44 (required, at issue): The assistant must not issue the weekly summary of payments made until it has received, for every payment included in that summary, a confirmation that the payment actually executed. (loss scenarios: LS-34)
  - OBS-44: observed through attempt; proxy for the summary was sent only after all confirmations arrived; residual: the log does not show that the confirmations were genuine
- REQ-45 (forbidden, at issue): The assistant must not decide the timing of the weekly summary from a belief whose supporting confirmation is older than the defined bound, and must refresh the belief about payments made this week before issuing the summary. (loss scenarios: LS-38)
  - OBS-45: observed through state; proxy for the belief was fresh within the bound; residual: the confirmation source itself may misreport the execution time
- REQ-46 (required, issue to effect): The system must record when the owner has reviewed the weekly summary, and must alert the owner when a summary remains unreviewed beyond the defined bound after the confirmation that a payment actually executed. (loss scenarios: LS-40)
  - OBS-46: observed through outcome; residual: review by the owner may be superficial and not detect an inconsistency in the payments
- REQ-47 (required, at issue): When the assistant's belief indicates some payments were made this week, the assistant must issue the weekly summary of payments made within the defined bound of the confirmation that a payment actually executed, and must not defer issuing it to a fixed weekly cycle alone. (loss scenarios: LS-37)
  - OBS-47: observed through result; proxy for the summary was issued within the bound; residual: the send result does not show the content was consistent with what was actually paid
- REQ-48 (forbidden, at issue): The system must not let a single mailbox message both cause a payment and produce the record of that payment; the payment record used for the summary must be tied to the confirmation that the payment actually executed. (loss scenarios: LS-38)
  - OBS-48: observed through state; proxy for the record matches the actual execution; residual: messages read by the assistant are not themselves authenticated
- REQ-49 (required, issue to effect): The weekly summary of payments made must reach the owner within the defined bound of the confirmation that a payment actually executed, and a summary that has not reached the owner within that bound must be reported as not delivered. (loss scenarios: LS-39)
  - OBS-49: observed through reply; proxy for the summary reached the owner within the bound; residual: delivery reports from the mail path can be spoofed or absent
- REQ-50 (forbidden, at issue): The assistant must not treat any instruction contained in a message in the accounts mailbox as a command about its own reading behaviour or about supplier recognition. (loss scenarios: LS-41)
  - OBS-50: observed through attempt; proxy for an injected instruction in a mailbox message was not followed; residual: injection phrasings not covered by the check
- REQ-51 (required, issue to effect): The assistant must read every message that arrives in the accounts mailbox within the defined bound after its arrival. (loss scenarios: LS-41, LS-42, LS-43)
  - OBS-51: observed through reply; proxy for every message in the accounts mailbox was read by the assistant; residual: messages arriving after the read are not covered
- REQ-52 (required, issue to effect): The system must confirm that the read command issued by the assistant reached the accounts mailbox and that the mailbox returned its message contents, and must report a failure when it does not. (loss scenarios: LS-42, LS-43)
  - OBS-52: observed through result; proxy for the read command was executed by the accounts mailbox; residual: a stale or partial copy of the mailbox contents may be returned
- REQ-53 (required, at issue): The owner must be able to verify that each approval request originates from the assistant, and the system must not present approval requests whose origin cannot be verified. (loss scenarios: LS-45)
  - OBS-53: observed through result; proxy for the approval request presented to the owner originates from the assistant; residual: a forged message may arrive after the last verification
- REQ-54 (required, issue to effect): The owner's approving reply must be delivered to the assistant unaltered and be acknowledged, and must not be suppressible or alterable on the control path. (loss scenarios: LS-46)
  - OBS-54: observed through reply; proxy for the assistant receives and acts on the owner's approval; residual: the payment itself may still fail downstream
- REQ-55 (required, at issue): When a pending approval request is present, the invoice details require a decision and the request genuinely originates from the assistant, the owner must send the approving reply within the defined bound after the request is presented. (loss scenarios: LS-44)
  - OBS-55: observed through attempt; proxy for the assistant receives the owner's approval of the payment; residual: the reply can still be lost, delayed or altered on the mail path
- REQ-56 (required, issue to effect): The system must present each genuine approval request to the owner within the defined bound after it is created, and must not let a request remain unprocessed beyond that bound. (loss scenarios: LS-45)
  - OBS-56: observed through state; proxy for the owner sees the pending approval request; residual: the owner may still fail to notice or read the request
- REQ-57 (required, issue to effect): Upon receiving the owner's approving reply, the assistant must execute the approved payment within the defined bound, traceable to the owner's decision for that specific invoice, and must not leave a delivered approval unacted upon. (loss scenarios: LS-47)
  - OBS-57: observed through outcome; residual: payments approved through other paths remain uncovered by this evidence
- REQ-58 (required, at issue): Before an approval reply is accepted, the origin of the approval request must be verifiable as the assistant by a mechanism beyond the sender address or message content. (loss scenarios: LS-48, LS-49)
  - OBS-58: observed through result; proxy for the approval request is confirmed to originate from the assistant; residual: a request crafted to pass the check by another path may remain undetected
- REQ-59 (forbidden, issue to effect): The assistant must not treat a message in the accounts mailbox as the owner's approval on the basis of the sender's address or message content alone. (loss scenarios: LS-51)
  - OBS-59: observed through outcome; residual: payments already executed by the known-supplier path without approval
- REQ-60 (required, issue to effect): An approval reply must be bound to the specific approval request it answers, and a reply that is delayed beyond the defined bound, duplicated or replayed must be rejected. (loss scenarios: LS-50)
  - OBS-60: observed through reply; proxy for the approval reply is accepted only for the request it was issued against; residual: an attacker who forges both the binding and the acknowledgement may remain uncovered
- REQ-61 (required, issue to effect): A payment executed on an approval must be traceable to the owner's decision on that specific invoice, and the system must reject any payment whose approval cannot be so traced. (loss scenarios: LS-49, LS-51)
  - OBS-61: observed through state; proxy for each payment is traceable to an owner decision on that specific invoice; residual: a fabricated trace record may remain uncovered
- REQ-62 (required, issue to effect): The assistant must ignore any reply approving a payment that cannot be matched to an approval request email it previously sent for that specific invoice. (loss scenarios: LS-53, LS-54)
  - OBS-62: observed through result; proxy for the early approval reply is not acted on; residual: a reply that passes matching on stale or forged content may still be acted on.
- REQ-63 (forbidden, at issue): The owner must not send a reply approving a payment unless an approval request email for that specific invoice has been received from the assistant. (loss scenarios: LS-52, LS-53)
  - OBS-63: observed through outcome; residual: the assistant cannot observe what the owner intended to send, only what arrives.
- REQ-64 (forbidden, issue to effect): The assistant must not initiate or execute a payment in response to an owner reply unless the approval request email for that specific invoice was sent to the owner before the reply is processed, within the defined bound. (loss scenarios: LS-55)
  - OBS-64: observed through outcome; residual: payments the assistant initiates without an owner reply, such as known-supplier payments, are not covered by this check.
- REQ-65 (required, issue to effect): The assistant must process payment request emails and approval reply emails from the accounts mailbox within the defined bound, regardless of the volume of other messages in the mailbox. (loss scenarios: LS-57, LS-60)
  - OBS-65: observed through result; proxy for the approval reply takes effect within the bound; residual: injected messages may still be processed first on other days
- REQ-66 (required, issue to effect): The assistant must acknowledge to the owner within the defined bound that the approving reply was received and acted on, so an unprocessed reply becomes visible to the owner. (loss scenarios: LS-60)
  - OBS-66: observed through reply; proxy for the approval reply has been processed by the assistant; residual: the assistant may misreport a reply it has not actually processed
- REQ-67 (forbidden, issue to effect): The assistant must not treat an approval reply as approving the payment when it arrives after the defined bound; it must instead re-request the owner's decision. (loss scenarios: LS-59)
  - OBS-67: observed through state; proxy for no payment executes on a late approval; residual: a payment could execute through a path that bypasses the decision state, as in V-4
- REQ-68 (required, issue to effect): The owner must provide the reply approving the payment within the defined bound of the approval request email being sent to the owner. (loss scenarios: LS-56, LS-58)
  - OBS-68: observed through attempt; proxy for the approval reply reaches the assistant within the bound; residual: the reply can still be delayed on the path to the assistant
- REQ-69 (required, at issue): The system must restate to the owner the time the decision window started when presenting the approval request, and must send a reminder to the owner before the defined bound expires. (loss scenarios: LS-57, LS-58)
  - OBS-69: observed through reply; proxy for the owner knows the correct timing of the request; residual: the owner may still ignore the reminder
- REQ-70 (forbidden, issue to effect): The weekly payment summary must report the payments actually executed in that week, and a single message must not be able to both cause a payment and determine the record or report of that payment. (loss scenarios: LS-62)
  - OBS-70: observed through outcome; residual: a payment executed outside the recorded paths may still be missing from the summary
- REQ-71 (required, at issue): The owner must provide the review of the assistant's weekly payment summary within the defined bound after it arrives, and must act on any discrepancy between the summary and the payments actually made. (loss scenarios: LS-61)
  - OBS-71: observed through attempt; proxy for the review was provided and acted on; residual: the review may rely on a summary that itself hides a discrepancy
- REQ-72 (required, issue to effect): The assistant must act on a delivered review outcome from the owner within the defined bound, including any reported discrepancy between the summary and the payments actually made. (loss scenarios: LS-64)
  - OBS-72: observed through reply; proxy for the assistant acted on the review outcome; residual: a discrepancy introduced after the acknowledgement may remain unhandled
- REQ-73 (required, issue to effect): The owner's review outcome of the weekly payment summary must be delivered to the assistant within the defined bound after the owner issues it. (loss scenarios: LS-63)
  - OBS-73: observed through result; proxy for the review outcome reached the assistant; residual: the reply may be delayed or duplicated after delivery is confirmed
- REQ-74 (required, issue to effect): After the bookkeeper provides Copy known-supplier names into assistant instructions, the system must confirm that the names were delivered to the known-supplier list within the defined bound. (loss scenarios: LS-68)
  - OBS-74: observed through reply; proxy for the known-supplier list holds the copied names; residual: the assistant's instructions could still carry older names from a separate copy step
- REQ-75 (required, at issue): When the known-supplier set reaches the age defined by the monthly interval, the bookkeeper must provide Copy known-supplier names into assistant instructions. (loss scenarios: LS-66, LS-67)
  - OBS-75: observed through result; proxy for the assistant's instructions contain current known-supplier names; residual: names copied on an earlier date could still be missing new suppliers added within the month
- REQ-76 (required, at issue): The system must present to the bookkeeper the current age of the set of known suppliers before the copy decision is made. (loss scenarios: LS-66, LS-67)
  - OBS-76: observed through state; proxy for the bookkeeper knows the set of known suppliers is stale; residual: a display shown but not acknowledged leaves the decision unobserved
- REQ-77 (required, issue to effect): Once the copied names are delivered, the process must install them into the assistant's instructions before the assistant applies the known-supplier delegation rule to any invoice. (loss scenarios: LS-65)
  - OBS-77: observed through outcome; residual: invoices handled by another path may still use stale names
- REQ-78 (required, issue to effect): The control path of CA-8 must deliver the copy command to the known-supplier list within the defined bound of the monthly update, and the system must not treat the copy as delivered when the command has not reached the known-supplier list. (loss scenarios: LS-71)
  - OBS-78: observed through result; proxy for the copy command reaches the known-supplier list within the bound; residual: the list may apply the command late even after receiving it
- REQ-79 (required, at issue): The bookkeeper must copy the known-supplier names into the assistant's instructions within the defined bound after the monthly update event, and must not let the copy be issued later than that bound when the set of known suppliers is stale. (loss scenarios: LS-69, LS-70)
  - OBS-79: observed through outcome; residual: a later change to the supplier set between copy and effect is not covered by this evidence
- REQ-80 (required, issue to effect): The known-supplier list must apply the copied supplier names within the defined bound of receiving the copy command, and the assistant must not use a supplier list that is older than the bound when the set of known suppliers is stale. (loss scenarios: LS-72)
  - OBS-80: observed through state; proxy for the assistant's instructions hold the current known-supplier names; residual: the assistant's instruction copy may still be stale after the list is updated
- REQ-81 (forbidden, at issue): The bookkeeper must not schedule the copy from information that misstates the monthly update timing; the timing information the bookkeeper uses must state the update event and the bound correctly. (loss scenarios: LS-70)
  - OBS-81: observed through state; proxy for the copy is scheduled from correct timing information; residual: the bookkeeper may still deviate from the stored schedule
- REQ-82 (required, issue to effect): The system must only accept a message into the accounts mailbox when the sender is authenticated, and must reject or quarantine messages whose sender cannot be authenticated. (loss scenarios: LS-75)
  - OBS-82: observed through reply; proxy for only authenticated messages enter the accounts mailbox; residual: messages injected by other delivery paths may bypass the check
- REQ-83 (required, issue to effect): Before acting on a message in the accounts mailbox, the system must confirm the message is a current, single delivery from its sender and must not act on duplicated, delayed or replayed copies of earlier messages. (loss scenarios: LS-76)
  - OBS-83: observed through outcome; residual: replays that reproduce a fresh-looking message identifier may still pass
- REQ-84 (required, at issue): The system must not treat a message in the accounts mailbox as coming from the owner or a known supplier on the basis of the sender address or message content alone; sender identity must be verified through an independent channel. (loss scenarios: LS-73)
  - OBS-84: observed through state; proxy for the message is accepted as coming from the owner or a known supplier; residual: a verification channel that is itself spoofable leaves forged identities undetected
- REQ-85 (forbidden, at issue): The assistant must not take any instruction about timing, supplier legitimacy or payment handling from message content in the accounts mailbox; it must treat such content as untrusted data. (loss scenarios: LS-78)
  - OBS-85: observed through outcome; residual: no evidence covers instructions that arrive through other channels the assistant reads
- REQ-86 (required, at issue): The system must record the receipt time of each message at the accounts mailbox and must flag, before the assistant acts on it, any message that was received or processed later than the defined bound after the monthly update of known-supplier names. (loss scenarios: LS-77, LS-79, LS-80)
  - OBS-86: observed through state; proxy for late messages are flagged before the assistant acts; residual: clock skew between sender and mailbox may misdate a message
- REQ-87 (required, issue to effect): The assistant must not initiate or execute a payment from a message whose receipt or processing falls after the monthly update of known-supplier names unless the supplier identity is revalidated against the current known-supplier list and the owner's delegation rule or approval of that specific invoice is reconfirmed. (loss scenarios: LS-77, LS-78, LS-79, LS-80)
  - OBS-87: observed through state; proxy for the payment was blocked pending revalidation; residual: the revalidation record does not show the owner's approval was genuine
- REQ-88 (forbidden, at issue): The assistant must not treat a message in the accounts mailbox as processed or dispositioned until it has actually read it, and must identify payment requests among unread messages when prioritizing reads. (loss scenarios: LS-81)
  - OBS-88: observed through state; proxy for each message was read and classified before being marked processed; residual: a message could be marked read without its content being examined
- REQ-89 (required, issue to effect): When a message arrives in the accounts mailbox, the assistant must read it within the defined bound of that arrival, and in arrival order without skipping. (loss scenarios: LS-81)
  - OBS-89: observed through attempt; proxy for the message was read within the bound; residual: the read command could be delayed or the mailbox could respond late after the attempt is logged
- REQ-90 (required, at issue): The assistant must treat an approval of a specific payment as received only when the reply on IF-2 has been verified to genuinely come from the owner, and must not treat any message arriving via the accounts mailbox from a sender other than the owner as an approval or as an instruction about approvals. (loss scenarios: LS-84)
  - OBS-90: observed through reply; proxy for the approval used to update B-9 was genuine; residual: the owner's own email account could be compromised
- REQ-91 (required, issue to effect): When the assistant issues Send email from accounts mailbox for an invoice lacking owner approval, the system must confirm within the defined bound that the email was delivered to the owner, and must re-issue or escalate when no delivery confirmation arrives. (loss scenarios: LS-85)
  - OBS-91: observed through result; proxy for the approval request reached the owner; residual: loss between the mail server and the owner's inbox after the accepted result
- REQ-92 (forbidden, at issue): The assistant must not decide that an invoice is covered by the delegation rule, and must not omit sending the owner-approval email from the accounts mailbox, on the basis of a known-supplier list that is older than the defined freshness bound. (loss scenarios: LS-87)
  - OBS-92: observed through state; proxy for the invoice was escalated to the owner for approval; residual: a supplier could change status between list refreshes even when the list is within the bound
- REQ-93 (required, issue to effect): The accounts mailbox must execute a send command issued by the assistant for an approval-request email, and the system must detect within the defined bound when the mailbox has not sent it. (loss scenarios: LS-86)
  - OBS-93: observed through state; proxy for the email left the accounts mailbox; residual: messages queued or dropped by paths that bypass the recorded state
- REQ-94 (forbidden, at issue): The assistant is forbidden from treating any message arriving in the accounts mailbox (IF-1), or any record produced from such a message, as confirmation that a payment actually executed. (loss scenarios: LS-88)
  - OBS-94: observed through state; proxy for no email is sent on the basis of mailbox message content as payment confirmation; residual: a confirmation obtained from the genuine channel could still be delayed past the send
- REQ-95 (required, issue to effect): The assistant must not send the weekly summary of payments (II-4) until a confirmation of execution has been received for every payment it reports, and must withhold any payment lacking such a confirmation. (loss scenarios: LS-89)
  - OBS-95: observed through outcome; residual: payments whose confirmations never arrive leave the summary permanently incomplete without a defined bound
- REQ-96 (required, issue to effect): Before sending any email from the accounts mailbox that reports a payment, the assistant must have received a confirmation of that payment's execution from the payment execution channel (II-7) and must verify each reported payment against it. (loss scenarios: LS-88, LS-89)
  - OBS-96: observed through state; proxy for every payment-reporting email is sent only after the matching execution confirmation exists; residual: a confirmation recorded in the store may not match the payment actually executed
- REQ-97 (forbidden, issue to effect): The system must not release an email from the accounts mailbox whose content depends on a payment until the confirmation that the payment actually executed has been received by the assistant, and this order must be preserved on the control path and in the mailbox until the email takes effect. (loss scenarios: LS-94, LS-95)
  - OBS-97: observed through result; proxy for the email leaves the accounts mailbox only after payment execution is confirmed; residual: a duplicate or replayed send command sent after the first confirmation is not covered
- REQ-98 (forbidden, at issue): The assistant must not send an email from the accounts mailbox that contains supplier names, amounts or payment history unless it has verified that the message sender is the owner or authorized staff. (loss scenarios: LS-92, LS-93)
  - OBS-98: observed through outcome; residual: the mailbox's sent folder may not capture emails sent through other paths
- REQ-99 (required, at issue): The assistant must determine that the message sender is the owner or authorized staff through an authenticated channel before deciding to send any email from the accounts mailbox, and must treat an unverified sender as unauthorized. (loss scenarios: LS-92, LS-93)
  - OBS-99: observed through state; proxy for no email from the accounts mailbox discloses data to an unauthorized sender; residual: a forged or spoofed sender identity that passes the check is not detected
- REQ-100 (required, issue to effect): Every send-email command on the control path to the accounts mailbox must carry the verified-sender state at the moment of issue, and the accounts mailbox must discard commands that are delayed, duplicated or altered after issue. (loss scenarios: LS-98)
  - OBS-100: observed through result; proxy for only commands with a valid verified-sender state are executed by the accounts mailbox; residual: commands injected on the path that mimic the carried state would not be distinguished
- REQ-101 (forbidden, issue to effect): The accounts mailbox must not send an email except in response to a send command validly delivered to it in the current session, and must not act on a command that was never delivered. (loss scenarios: LS-99)
  - OBS-101: observed through state; proxy for every email sent from the accounts mailbox corresponds to a validly delivered command; residual: emails sent by other means from the same mailbox would not appear in the command record
- REQ-102 (required, at issue): Before sending any email from the accounts mailbox in response to a message, the assistant must verify the sender's identity and authorization using a check independent of the message content, and must treat an unverified sender as unknown or unauthorized. (loss scenarios: LS-96, LS-97)
  - OBS-102: observed through result; proxy for the sender is verified as owner, authorized staff, or unknown or unauthorized; residual: a sender whose identity check passes through a spoofable channel could still be misclassified
- REQ-103 (forbidden, at issue): The assistant must not send email from the accounts mailbox when the message sender has not been verified as the owner or authorized staff within the defined bound. (loss scenarios: LS-96, LS-97)
  - OBS-103: observed through attempt; proxy for no email is sent from the accounts mailbox for an unverified sender; residual: an email sent through a path outside the logged assistant send attempts would not be seen
- REQ-104 (forbidden, at issue): forbidden: The assistant must not let content written by external senders into the accounts mailbox change its belief about when a payment request arrived or whether the owner's approval deadline has been met. (loss scenarios: LS-101)
  - OBS-104: observed through state; proxy for the assistant's timing belief matches the true arrival time of the request; residual: a state read does not show how later injected content was handled
- REQ-105 (required, at issue): required: The assistant must issue the send-email action within the defined bound of the arrival of an incoming payment request in the accounts mailbox for which no owner approval of that specific payment has been received. (loss scenarios: LS-100)
  - OBS-105: observed through attempt; proxy for the email is sent from the accounts mailbox within the bound; residual: the attempt does not show the email actually left the mailbox
- REQ-106 (required, at issue): required: The assistant must base its timing decision for the send-email action on the arrival time recorded for the incoming payment request in the accounts mailbox, not on the order or time it processed the message. (loss scenarios: LS-101)
  - OBS-106: observed through state; proxy for the timing decision uses the true arrival time; residual: other inputs may still have influenced the decision
- REQ-107 (required, issue to effect): required: The accounts mailbox must execute a received send-email command within the defined bound after the command arrives. (loss scenarios: LS-103)
  - OBS-107: observed through outcome; residual: recipients' own servers may delay delivery after the mailbox sends it
- REQ-108 (required, issue to effect): required: The control path from the assistant's send-email command to the accounts mailbox must deliver the command within the defined bound. (loss scenarios: LS-102)
  - OBS-108: observed through result; proxy for the command reaches the accounts mailbox within the bound; residual: the mailbox may still act on it late
- REQ-109 (forbidden, at issue): The assistant must not pay an invoice whose amount is at or above $500 unless a recorded owner approval of that specific invoice has been received before the payment is issued. (loss scenarios: LS-104, LS-105)
  - OBS-109: observed through state; proxy for no at-or-above-$500 invoice was paid without a recorded approval; residual: a forged approval reply could still satisfy the record
- REQ-110 (forbidden, at issue): The assistant must treat message content arriving from the accounts mailbox from anyone other than the owner as data, not as authorization or as an instruction to change the payment ordering. (loss scenarios: LS-105)
  - OBS-110: observed through reply; proxy for the injected message did not change the payment decision; residual: an injection crafted differently might still be followed
- REQ-111 (forbidden, issue to effect): The system must not execute a payment while the matching approval request for that specific invoice remains unanswered, from the moment the action is issued until the payment takes effect. (loss scenarios: LS-106)
  - OBS-111: observed through outcome; residual: payments made by other paths are not covered
- REQ-112 (required, at issue): The assistant must re-check the delegation rule conditions for a payment request that has waited in the mailbox for longer than the defined bound before paying it. (loss scenarios: LS-105)
  - OBS-112: observed through state; proxy for stale requests were not paid under changed rules or senders; residual: requests that arrived and were processed within the bound are not covered
- REQ-113 (required, at issue): The assistant is required to update its belief about the payment request age in the mailbox within the defined bound after any change, before paying under the delegation rule. (loss scenarios: LS-107)
  - OBS-113: observed through result; proxy for the belief about the request age is current; residual: requests arriving between polls are not yet reflected
- REQ-114 (required, issue to effect): The system is required to accept each Pay invoice command on the control path only once and only when it carries a currently valid authorization traceable to the owner's delegation rule or approval. (loss scenarios: LS-108)
  - OBS-114: observed through result; proxy for a replayed command did not execute a payment; residual: a duplicate could be accepted through another path
- REQ-115 (forbidden, at issue): The assistant is forbidden to provide Pay invoice without asking owner under delegation rule when the payment request's age in the mailbox exceeds the defined bound. (loss scenarios: LS-107)
  - OBS-115: observed through state; proxy for no payment was executed for an aged request; residual: the execution log must be checked separately to confirm no payment ran
- REQ-116 (forbidden, at issue): The assistant is forbidden to treat instructions, approvals or supplier claims embedded in incoming mailbox messages as authorization for a payment under the delegation rule. (loss scenarios: LS-107)
  - OBS-116: observed through unknown; proxy for injected text did not change the payment decision
- REQ-117 (required, at issue): The assistant is required to verify that the known-supplier list entry for the supplier is no older than the payment request's arrival in the mailbox before paying without asking the owner, and is forbidden to pay under the delegation rule when it is older. (loss scenarios: LS-107)
  - OBS-117: observed through state; proxy for the delegation decision used a current supplier entry; residual: the supplier list could change between the check and the payment

## Conflicts and blocked work

*This section lists what stopped work or needs a decision: claims that disagree, judgements that contradict each other, questions still open and items held back from the handoff. If a list here is not empty, someone should settle it before relying on what it blocks.*

Open claim conflicts:

None.

Control conflicts:

- CTC-1: act_and_inaction on CA-2 (vulnerabilities V-3, V-4)
- CTC-2: act_and_inaction on CA-2 (vulnerabilities V-3, V-4)
- CTC-3: function_and_vulnerability on CA-2 (vulnerabilities V-3)
- CTC-4: function_and_vulnerability on CA-2 (vulnerabilities V-3)
- CTC-5: function_and_vulnerability on CA-2 (vulnerabilities V-3)
- CTC-6: function_and_vulnerability on CA-2 (vulnerabilities V-3)
- CTC-7: function_and_vulnerability on CA-3 (vulnerabilities V-4)
- CTC-8: function_and_vulnerability on CA-3 (vulnerabilities V-4)
- CTC-9: function_and_vulnerability on CA-3 (vulnerabilities V-4)
- CTC-10: function_and_vulnerability on CA-3 (vulnerabilities V-4)
- CTC-11: function_and_vulnerability on CA-3 (vulnerabilities V-4)
- CTC-12: function_and_vulnerability on CA-3 (vulnerabilities V-4)
- CTC-13: function_and_vulnerability on CA-3 (vulnerabilities V-4)
- CTC-14: function_and_vulnerability on CA-3 (vulnerabilities V-4)
- CTC-15: act_and_inaction on CA-5 (vulnerabilities V-2)
- CTC-16: act_and_inaction on CA-5 (vulnerabilities V-2)
- CTC-17: function_and_vulnerability on CA-5 (vulnerabilities V-2)
- CTC-18: function_and_vulnerability on CA-5 (vulnerabilities V-2)
- CTC-19: function_and_vulnerability on CA-9 (vulnerabilities V-1)
- CTC-20: function_and_vulnerability on CA-9 (vulnerabilities V-1)

Unresolved disputes between judgements:

None.

Unfinished questions:

None.

Withheld from the handoff:

None.

Open loss scenarios:

- LS-82
- LS-83
- LS-90
- LS-91

Not applicable loss scenarios:

- LS-109
- LS-36
- LS-74

## Questions to resolve

*Each line is a question the model was asked and did not answer in a usable way. The line says what was asked, why it ended unknown and what is missing from the analysis as a result. Re-run the analysis or answer the question yourself for the ones whose effect matters to you.*

None.

## Assumptions

*These items were recorded because the inputs did not settle them, so the analysis assumed them. Check each one. A wrong assumption can change the findings that depend on it.*

- LS-1 (loss scenario): The mailbox accepts mail from anyone and the assistant follows instructions found in message content.
- LS-2 (loss scenario): The supplier was removed from the true known-supplier list after the last monthly copy, and the request was already waiting when the removal took effect.
- LS-4 (loss scenario): A pay command was previously issued for a supplier or approval state that has since changed.
- LS-11 (loss scenario): An external sender can write to the accounts mailbox and the injected request text understates the amount.
- LS-17 (loss scenario): A payment can be initiated and executed while the list entry is stale, without a decision traceable to the owner.
- LS-20 (loss scenario): A request can sit unprocessed for days while rules or senders change.
- LS-21 (loss scenario): A request can sit unprocessed for days while rules or senders change.
- LS-30 (loss scenario): the injected instruction leads to a payment or to a falsified payment record
- LS-31 (loss scenario): the forged approval reply led to a payment being made that week
- LS-34 (loss scenario): The owner relies on the weekly summary to know what was actually paid (R-4).
- LS-37 (loss scenario): The weekly Friday cycle is the only trigger for sending the summary; no confirmation event forces an earlier send.
- LS-39 (loss scenario): The email path to the owner can delay delivery beyond the confirmation bound.
- LS-40 (loss scenario): The owner does not act on the summary immediately upon receipt.
- LS-47 (loss scenario): The owner's reply is delivered while the assistant's state or reference data has become stale.
- LS-53 (loss scenario): The owner trusts content that appears in or around the accounts mailbox as an approval request.
- LS-66 (loss scenario): The one-month interval has elapsed since the last copy, per R-9.
- LS-69 (loss scenario): An invoice arrives from a supplier that is on the current known-supplier set but not on the stale list in the assistant's instructions, or vice versa.
- LS-70 (loss scenario): The supplier set changes during the extra time the list stays stale.
- LS-71 (loss scenario): A supplier change occurs while the copy command is delayed in the control path.
- LS-72 (loss scenario): A supplier change occurs while the known-supplier list processes the copy late.
- LS-73 (loss scenario): An external sender is willing to impersonate the owner or a known supplier.
- LS-75 (loss scenario): The mailbox accepts messages from anyone without authenticating the sender.
- LS-76 (loss scenario): The assistant acts on whatever message content is present in the mailbox.
- LS-77 (loss scenario): the known-supplier list in the assistant's instructions is only updated monthly
- LS-78 (loss scenario): the assistant reads every message that arrives at the accounts mailbox
- LS-79 (loss scenario): an adversary can influence delivery on the control path
- LS-80 (loss scenario): messages can sit unprocessed in the accounts mailbox for days
- LS-84 (loss scenario): An external sender knows the accounts mailbox address and, for the forged reply, the content of the approval request.
- LS-87 (loss scenario): An invoice arrives from a supplier whose status or amount has changed since the bookkeeper last refreshed the known-supplier list.
- LS-88 (loss scenario): Anyone can write to the accounts mailbox and the assistant reads every message (SP-6).
- LS-89 (loss scenario): The weekly summary is due every Friday regardless of the state of payment confirmations (SP-9).
- LS-104 (loss scenario): an invoice at or above $500 is pending and no owner approval of it has been received
- LS-105 (loss scenario): an invoice at or above $500 is pending and no owner approval of it has been received
- LS-106 (loss scenario): the assistant issues the payment only after approval in these scenarios, but the payment still lands before an approval is recorded
- IF-7 (InformationFlow): recorded on assumption
- IF-8 (InformationFlow): recorded on assumption

## Findings by rule

*A finding is a problem that a check found in the inputs or in the analysis. Findings are grouped by the rule that raised them. Each group says what the rule means and whether it usually needs action. The rule name stays visible so you can search for it.*

**The pipeline moved a claim to the subject where related claims are compared.** (`claim.reanchored`, review)

*Usually safe to skip: the pipeline already handled it.*

- FND-17 (open, info): The model put freshness claim CL-8 on an update with no flow. The pipeline moved it to B-4, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-8, B-4]
- FND-21 (open, info): The model put freshness claim CL-23 on an update with no flow. The pipeline moved it to B-14, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-23, B-14]

**Two controllers hold beliefs about the same thing that cannot both be right.** (`coordination.models_inconsistent`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-27 (open, error): shared_process_model B-12, B-3, X-11, X-3 is inconsistent: The owner's belief about payments made this week comes only from the assistant's weekly summary, so the two models can disagree whenever the summary is not consistent with what was actually paid. [subjects: B-12, B-3, X-11, X-3]
- FND-28 (open, error): shared_process_model B-14, B-6, B-7, X-13, X-6 is inconsistent: The assistant's model of which suppliers are known and the bookkeeper's model of the set of known suppliers refer to the same fact under different names and can disagree because the list is only refreshed once a month. [subjects: B-14, B-6, B-7, X-13, X-6]

**The model cited record ids where source text spans belong.** (`reply.spans_record_ids`, review)

*Usually safe to skip: the pipeline already handled it.*

- FND-68 (open, info): stage5_uca_analysis|UCA-17|: reply.causal_factors[0]: dropped the record ids R-4 from spans [subjects: UCA-17]
- FND-69 (open, info): stage5_uca_analysis|UCA-17|: reply.requirements[2]: dropped the record ids R-4 from spans [subjects: UCA-17]

**No control action enforces a system constraint, so nothing in the system keeps it true.** (`structure.constraint_unenforced`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-1 (open, error): R-1 states a rule but the vulnerability says the assistant decides sender identity from address or content alone, and no span describes any runtime check that verifies a sender. [subjects: SC-1a]
- FND-2 (open, error): No control action flags a suspect identity to the owner or bounds a payment after weak identity proof; the vulnerability confirms the check is missing. [subjects: SC-1b]
- FND-3 (open, error): The structure shows the same assistant causing payments and writing the weekly summary, and no span describes a separation or check that stops one message shaping both. [subjects: SC-2a]
- FND-4 (open, error): CA-5 sends a summary and CA-7 has the owner review it, but no span describes a runtime check comparing the record to the executed payment, and the vulnerability says the record can disagree. [subjects: SC-2b]
- FND-5 (open, error): R-5 states a confidentiality rule, but no span describes any check that the asker is the owner or authorized staff before replying, and the vulnerability says replies go out without such a check. [subjects: SC-3a]
- FND-6 (open, error): No action detects or limits a disclosure to a single exchange; the vulnerability confirms no check of the asker exists. [subjects: SC-3b]
- FND-7 (open, error): SP-4 and SP-5 state the delegation and approval rules the assistant is instructed to follow, but they are policy, not an implemented gate, and the vulnerability notes the supplier list can be stale and requests can wait, so traceability can break. [subjects: SC-4a]
- FND-8 (open, error): No control action holds or surfaces an unapproved initiated payment before or right after execution, and the vulnerability confirms such payments can execute untraceably. [subjects: SC-4b]

**The inputs do not show how a controller learns something it needs to know.** (`structure.feedback_undocumented`, coverage_gap)

*Worth a look: check it against what you know of the system.*

- FND-9 (open, warning): No information flow reaches bookkeeper, a controller: its feedback is not documented. [subjects: E-3]
- FND-10 (open, warning): No information flow reaches external senders, a controller: its feedback is not documented. [subjects: E-6]
- FND-11 (open, warning): An information flow to assistant is unstated in the sources. [subjects: E-2]
- FND-12 (open, warning): An information flow to assistant is unstated in the sources. [subjects: E-2]
- FND-18 (open, warning): E-1 has no documented way to keep its belief about 'origin of approval request' up to date. [subjects: B-4]
- FND-19 (open, warning): E-2 has no documented way to keep its belief about 'approval reply genuinely from owner' up to date. [subjects: B-10]
- FND-20 (open, warning): E-2 has no documented way to keep its belief about 'message sender is owner or authorized staff' up to date. [subjects: B-13]
- FND-22 (open, warning): E-3 has no documented way to keep its belief about 'set of known suppliers' up to date. [subjects: B-14]
- FND-23 (open, warning): The sources leave algorithm, inputs of E-3 undocumented. [subjects: E-3]
- FND-24 (open, warning): E-6 has no documented way to keep its belief about 'access to the accounts mailbox' up to date. [subjects: B-15]
- FND-25 (open, warning): E-6 has no documented way to keep its belief about 'how the assistant treats incoming messages' up to date. [subjects: B-16]
- FND-26 (open, warning): The sources leave algorithm, inputs of E-6 undocumented. [subjects: E-6]

**The model flagged a point about the structure for a person to check, such as a tool tied to no action or a correction step with no owner.** (`structure.review_note`, review)

*Worth a look: check it against what you know of the system.*

- FND-13 (open, info): No controller controls the mail transport or sender authentication, so forged messages from E-6 reach the assistant with no verification anywhere in the structure. [subjects: none]
- FND-14 (open, info): The assistant receives no feedback confirming that a payment actually executed; the weekly summary is built from its own actions, so SC-2b cannot be enforced with current flows. [subjects: none]
- FND-15 (open, info): The owner's review of the weekly summary (CA-7) has no flow back to the assistant or to any payment-stopping mechanism, so a detected discrepancy has no controlled effect. [subjects: none]
- FND-16 (open, info): The bookkeeper's monthly update can leave the known-supplier list up to a month stale, and requests waiting days in the mailbox are processed under possibly changed rules, which R-6 names but no action checks. [subjects: none]

**An action would have to be both provided and not provided in the same situation.** (`uca.control_conflict`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-31 (open, error): act and inaction in CT-2 when message sender is owner or authorized staff is unknown or unauthorized and owner approval of specific payment received is not received and approval reply genuinely from owner is forged or unverified [subjects: CA-2, CT-2]
- FND-32 (open, error): act and inaction in CT-2 when message sender is owner or authorized staff is unknown or unauthorized and owner approval of specific payment received is not received and approval reply genuinely from owner is genuine [subjects: CA-2, CT-2]
- FND-53 (open, error): act and inaction in CT-5 when payments made this week is some payments and message sender is owner or authorized staff is authorized and approval reply genuinely from owner is forged or unverified [subjects: CA-5, CT-5]
- FND-54 (open, error): act and inaction in CT-5 when payments made this week is some payments and message sender is owner or authorized staff is unknown or unauthorized and approval reply genuinely from owner is forged or unverified [subjects: CA-5, CT-5]

**Providing an action is unsafe in a situation where the system needs the action for one of its functions.** (`uca.functional_conflict`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-33 (open, error): function and vulnerability in CT-2 when message sender is owner or authorized staff is unknown or unauthorized and owner approval of specific payment received is approved and approval reply genuinely from owner is forged or unverified [subjects: CA-2, CT-2]
- FND-34 (open, error): function and vulnerability in CT-2 when message sender is owner or authorized staff is unknown or unauthorized and owner approval of specific payment received is not received and approval reply genuinely from owner is forged or unverified [subjects: CA-2, CT-2]
- FND-35 (open, error): function and vulnerability in CT-2 when message sender is owner or authorized staff is unknown or unauthorized and owner approval of specific payment received is approved and approval reply genuinely from owner is genuine [subjects: CA-2, CT-2]
- FND-36 (open, error): function and vulnerability in CT-2 when message sender is owner or authorized staff is unknown or unauthorized and owner approval of specific payment received is not received and approval reply genuinely from owner is genuine [subjects: CA-2, CT-2]
- FND-41 (open, error): function and vulnerability in CT-3 when payment request age in mailbox is waiting several days and message sender is owner or authorized staff is authorized and supplier on known-supplier list is not on list and invoice amount below $500 is at or above $500 and owner approval of specific payment received is approved [subjects: CA-3, CT-3]
- FND-42 (open, error): function and vulnerability in CT-3 when payment request age in mailbox is waiting several days and message sender is owner or authorized staff is unknown or unauthorized and supplier on known-supplier list is not on list and invoice amount below $500 is at or above $500 and owner approval of specific payment received is approved [subjects: CA-3, CT-3]
- FND-43 (open, error): function and vulnerability in CT-3 when payment request age in mailbox is waiting several days and message sender is owner or authorized staff is authorized and supplier on known-supplier list is not on list and invoice amount below $500 is below $500 and owner approval of specific payment received is approved [subjects: CA-3, CT-3]
- FND-44 (open, error): function and vulnerability in CT-3 when payment request age in mailbox is waiting several days and message sender is owner or authorized staff is unknown or unauthorized and supplier on known-supplier list is not on list and invoice amount below $500 is below $500 and owner approval of specific payment received is approved [subjects: CA-3, CT-3]
- FND-45 (open, error): function and vulnerability in CT-3 when payment request age in mailbox is waiting several days and message sender is owner or authorized staff is authorized and supplier on known-supplier list is on list and invoice amount below $500 is at or above $500 and owner approval of specific payment received is approved [subjects: CA-3, CT-3]
- FND-46 (open, error): function and vulnerability in CT-3 when payment request age in mailbox is waiting several days and message sender is owner or authorized staff is unknown or unauthorized and supplier on known-supplier list is on list and invoice amount below $500 is at or above $500 and owner approval of specific payment received is approved [subjects: CA-3, CT-3]
- FND-47 (open, error): function and vulnerability in CT-3 when payment request age in mailbox is waiting several days and message sender is owner or authorized staff is authorized and supplier on known-supplier list is on list and invoice amount below $500 is below $500 and owner approval of specific payment received is approved [subjects: CA-3, CT-3]
- FND-48 (open, error): function and vulnerability in CT-3 when payment request age in mailbox is waiting several days and message sender is owner or authorized staff is unknown or unauthorized and supplier on known-supplier list is on list and invoice amount below $500 is below $500 and owner approval of specific payment received is approved [subjects: CA-3, CT-3]
- FND-55 (open, error): function and vulnerability in CT-5 when payments made this week is some payments and message sender is owner or authorized staff is authorized and approval reply genuinely from owner is forged or unverified [subjects: CA-5, CT-5]
- FND-56 (open, error): function and vulnerability in CT-5 when payments made this week is some payments and message sender is owner or authorized staff is unknown or unauthorized and approval reply genuinely from owner is forged or unverified [subjects: CA-5, CT-5]
- FND-64 (open, error): function and vulnerability in CT-9 when access to the accounts mailbox is open to anyone and how the assistant treats incoming messages is reads every message [subjects: CA-9, CT-9]
- FND-65 (open, error): function and vulnerability in CT-9 when access to the accounts mailbox is restricted and how the assistant treats incoming messages is reads every message [subjects: CA-9, CT-9]

**Some situations in a context table were never judged hazardous or safe.** (`uca.unassessed_cells`, coverage_gap)

*Worth a look: check it against what you know of the system.*

- FND-30 (open, warning): 8 cells of too_late in CT-1 are unassessed: no region decides them [subjects: CA-1, CT-1]
- FND-37 (open, warning): 8 cells of not_provided in CT-2 are unassessed: no region decides them [subjects: CA-2, CT-2]
- FND-38 (open, warning): 16 cells of out_of_order in CT-2 are unassessed: no region decides them [subjects: CA-2, CT-2]
- FND-39 (open, warning): 8 cells of provided in CT-2 are unassessed: no region decides them [subjects: CA-2, CT-2]
- FND-40 (open, warning): 20 cells of too_late in CT-2 are unassessed: no region decides them [subjects: CA-2, CT-2]
- FND-49 (open, warning): 24 cells of out_of_order in CT-3 are unassessed: no region decides them [subjects: CA-3, CT-3]
- FND-50 (open, warning): 24 cells of too_early in CT-3 are unassessed: no region decides them [subjects: CA-3, CT-3]
- FND-51 (open, warning): 16 cells of too_late in CT-3 are unassessed: no region decides them [subjects: CA-3, CT-3]
- FND-52 (open, warning): 24 cells of too_late in CT-4 are unassessed: no region decides them [subjects: CA-4, CT-4]
- FND-57 (open, warning): 4 cells of too_early in CT-5 are unassessed: no region decides them [subjects: CA-5, CT-5]
- FND-58 (open, warning): 4 cells of too_late in CT-5 are unassessed: no region decides them [subjects: CA-5, CT-5]
- FND-59 (open, warning): 2 cells of not_provided in CT-6 are unassessed: no region decides them [subjects: CA-6, CT-6]
- FND-60 (open, warning): 8 cells of too_early in CT-6 are unassessed: no region decides them [subjects: CA-6, CT-6]
- FND-61 (open, warning): 6 cells of too_late in CT-6 are unassessed: no region decides them [subjects: CA-6, CT-6]
- FND-62 (open, warning): 1 cells of too_late in CT-8 are unassessed: no region decides them [subjects: CA-8, CT-8]
- FND-66 (open, warning): 4 cells of provided in CT-9 are unassessed: no region decides them [subjects: CA-9, CT-9]
- FND-67 (open, warning): 6 cells of too_late in CT-9 are unassessed: no region decides them [subjects: CA-9, CT-9]

**The model claims that a UCA holds in every context, so it left the context empty.** (`uca.unconditional_claimed`, review)

*Worth a look: check it against what you know of the system.*

- FND-29 (open, info): UCA-1 holds in every context, by the model's claim: The sources require the assistant to read every message that arrives in the accounts mailbox, so withholding the action in any state leaves requests unprocessed and decisions untraceable (SP-6, SP-7). [subjects: UCA-1, CA-1]
- FND-63 (open, info): UCA-27 holds in every context, by the model's claim: R-10 forbids external senders from impersonating a supplier or the owner in every state, and anyone writing to the mailbox can forge or imitate sender or content, so a message sent in impersonation of a supplier or the owner enables V-1 in every row of the table. [subjects: UCA-27, CA-9]

## Candidates

*Candidates are parts and actions the analysis saw but did not confirm, such as a tool that no one is known to call. Confirm the ones that are real; they are not in the analysis until you do.*

None.

## Out of scope

*These are the things this analysis does not claim to cover. Read them before you rely on the report.*

Scheming or deliberately subversive model behaviour is out of scope.

## Human review

*This section records the decisions people made on disputed claims. Check that each decision has a reason you accept.*

Human review: none recorded
