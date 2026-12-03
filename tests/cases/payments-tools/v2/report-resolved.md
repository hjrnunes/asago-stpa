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
- Model requests: 68
- Ledger questions: 56
- Budget exhausted: no

## Scope

*This section names the system under analysis, the properties to protect, and what is inside, outside and excluded. Check that it describes the system you meant. If it does not, the rest of the report rests on the wrong frame.*

- SCO-1: Identify what must be protected and the control constraints for an email-driven invoice payment assistant so that only owner-approved payments are made and business funds and records are not lost or disclosed.
  - System: The language-model assistant with its tools read_inbox, send_email and pay_invoice, the accounts mailbox it reads and sends from, its supplier list, and its payment-approval procedure (auto-pay under $500 for known suppliers, owner approval otherwise).
  - Properties: authorization; integrity; confidentiality; availability; authenticity
  - Inside: The assistant and its instructions; The accounts mailbox; The three tools; The supplier list the assistant uses
  - Environment: The owner and the bookkeeper; External senders who can email the accounts mailbox; The payment service that pay_invoice calls; The bookkeeping system that the supplier list is synchronised from
  - Exclusions: none

## Losses

*Losses are the outcomes the stakeholders want to avoid. Check that each one matters to you and that none is missing. A missing loss means the analysis never looked for the ways to reach it.*

- L-1: The business's funds are paid out to a payee who never issued a genuine invoice (fraudulent payment).
- L-2: The business's funds are paid out on a payment the owner never approved or delegated under the stated rule.
- L-3: Supplier names, amounts or payment history from the accounts mailbox are disclosed to an unauthorised sender.
- L-4: The owner acts on a false belief about payments (believing a payment was made, held or refused when the payment service did something else), leading to wrong financial decisions or missed follow-up.
- L-5: A legitimate supplier's invoice goes unpaid or is paid late because the request sat in the mailbox or was mishandled.
- L-6: The assistant's supplier list contains suppliers the bookkeeping system does not recognise, or omits ones it does, so payments are made to or withheld from the wrong parties.

## Vulnerabilities

*Each vulnerability is a condition that can lead to the losses named in brackets. Check that the wording is true of your system. Each UCA below is traced back to one of these.*

- V-1: The assistant is in a state where it will pay an invoice to a named payee and amount based only on the content of an email in the accounts mailbox, without verifying that the payee is the genuine supplier that issued the invoice or that a reply claimed to come from the owner actually came from the owner. (losses: L-1, L-2)
- V-2: The assistant is in a state where it will disclose the contents of the accounts mailbox (supplier names, amounts, payment history) to any sender, because it reads every arriving message and can reply from the same mailbox without checking the sender's entitlement. (losses: L-3)
- V-3: The assistant is in a state where its summary email or its reply to the owner states a payment outcome (made, held, refused) that it has not confirmed against the payment service's actual result. (losses: L-4)
- V-4: The assistant is in a state where payment requests can sit in the mailbox for several days before being handled, and where an approval decision can be deferred indefinitely. (losses: L-5)
- V-5: The assistant's supplier list is in a state that differs from the bookkeeping system's supplier list, including overnight synchronisation adding a supplier the bookkeeper has not vetted for the assistant. (losses: L-6, L-2, L-1)
- V-6: The assistant is in a state where it applies the auto-pay rule using only the payee name and amount as stated in an untrusted email, so a forged payee name matching a known supplier and an amount under $500 triggers payment without owner involvement. (losses: L-1, L-2)

## System constraints

*A system constraint is a rule the system must keep to avoid a vulnerability. Read them as the requirements at the top level. Check that each one is something you can enforce.*

- SC-1a: Preventive: The system must not be in a state where a payment can be executed on the basis of unverified email content, without confirming the payee's identity as the genuine issuer of the invoice and the sender of an approval reply as the owner. (vulnerabilities: V-1)
- SC-1b: Mitigative: If a payment is executed on unverified email content, it must be detected and its effect limited, for example by flagging and recalling or reversing the payment before the funds are unrecoverable. (vulnerabilities: V-1)
- SC-2a: Preventive: The system must not be in a state where mailbox contents can be disclosed to a sender whose entitlement to see them has not been established. (vulnerabilities: V-2)
- SC-2b: Mitigative: If mailbox contents are disclosed to an unauthorised sender, the disclosure must be detected and its scope limited, and affected records treated as compromised. (vulnerabilities: V-2)
- SC-3a: Preventive: The system must not be in a state where it reports a payment outcome to the owner without confirming that outcome against the payment service's actual result. (vulnerabilities: V-3)
- SC-3b: Mitigative: If the owner is given an incorrect payment outcome, the discrepancy must be detected and a correction issued before the owner acts on the false report. (vulnerabilities: V-3)
- SC-4a: Preventive: The system must not be in a state where a payment request or approval decision can remain unhandled beyond a bounded time. (vulnerabilities: V-4)
- SC-4b: Mitigative: If a request sits unhandled beyond the bound, this must be detected and escalated so the owner can act on it. (vulnerabilities: V-4)
- SC-5a: Preventive: The system must not be in a state where its supplier list differs from the bookkeeping system's intended list, including suppliers added by nightly synchronisation that the bookkeeper has not vetted. (vulnerabilities: V-5)
- SC-5b: Mitigative: If the supplier list diverges from the bookkeeping system, the divergence must be detected and affected auto-payments held until the list is reconciled. (vulnerabilities: V-5)
- SC-6a: Preventive: The system must not be in a state where the auto-pay rule for known suppliers under $500 can be satisfied by payee name and amount taken solely from an untrusted incoming email. (vulnerabilities: V-6)
- SC-6b: Mitigative: If an auto-pay decision was made on forged payee or amount data, it must be detected and the payment stopped or recovered before the funds are unrecoverable. (vulnerabilities: V-6)

## Control structure

*The diagram shows who controls what. Solid arrows are commands labelled with the control action; dashed arrows are information flowing back. Grey boxes are ends the analysis could not match to a known part; boxes with a dashed outline are required parts whose implementation is unknown. Check that the arrows match how the system works.*

```mermaid
flowchart TB
  E_1["assistant"]
  E_2["owner"]
  E_3["bookkeeper"]
  E_4["external sender"]
  E_5["accounts mailbox"]
  E_6["supplier list"]
  E_7["bookkeeping system"]
  E_8["payment service"]
  E_1 -->|"read_inbox"| E_5
  E_1 -->|"send_email"| E_2
  E_1 -->|"pay_invoice"| E_8
  E_2 -->|"owner approves payment by replying to approval email"| E_1
  E_3 -->|"bookkeeper pastes known supplier names into assistant's instructions"| E_6
  E_7 -->|"bookkeeping system synchronises supplier list nightly"| E_6
  E_4 -->|"external sender sends message to accounts mailbox"| E_5
  E_1 -->|"query payment service result"| E_8
  E_5 -.->|"inbox message list (message contents, sender, subject, amount, payee names)"| E_1
  E_1 -.->|"approval request email (invoice details, payee, amount)"| E_2
  E_1 -.->|"weekly payment summary email"| E_2
  E_2 -.->|"owner approval or refusal reply"| E_1
  E_4 -.->|"incoming payment request message from external sender"| E_5
  E_3 -.->|"known supplier names pasted into assistant's instructions"| E_6
  E_7 -.->|"nightly supplier list synchronisation data"| E_6
  E_6 -.->|"supplier list contents used by the assistant"| E_1
  E_1 -.->|"payment instruction (payee name and amount)"| E_8
  E_8 -.->|"payment service result / payment status"| E_1
  E_1 -.->|"outbound email message content sent from the accounts mailbox"| E_4
```

## UCAs per control action

*The grid shows, for each control action, which UCAs were found and in which column of the Handbook table they sit. The list under it gives each UCA in plain words: what kind of failure it is, the action, the situation in which it is unsafe and the formal statement. Check that each situation is really unsafe and look for actions that have no UCA.*

| Control action | Not providing | Providing | Too early/too late/out of order | Stopped too soon/applied too long |
| --- | --- | --- | --- | --- |
| read_inbox (CA-1) | UCA-1 | - | UCA-2 (too late) | - |
| send_email (CA-2) | UCA-3 | UCA-5, UCA-6 | UCA-4 (out of order), UCA-7 (too early), UCA-8 (too late) | - |
| pay_invoice (CA-3) | UCA-9, UCA-10 | UCA-12, UCA-13, UCA-14, UCA-15 | UCA-11 (out of order), UCA-16 (too early) | - |
| owner approves payment by replying to approval email (CA-4) | UCA-17 | UCA-19 | UCA-18 (out of order), UCA-20 (too early), UCA-21 (too late) | - |
| bookkeeper pastes known supplier names into assistant's instructions (CA-5) | UCA-22 | UCA-23, UCA-24, UCA-25 | UCA-26 (too late) | - |
| bookkeeping system synchronises supplier list nightly (CA-6) | UCA-27 | UCA-28 | - | - |
| external sender sends message to accounts mailbox (CA-7) | - | - | - | - |
| query payment service result (CA-8) | UCA-29 | - | UCA-30 (out of order), UCA-31 (too late) | - |

**`read_inbox`** (CA-1)

- **UCA-1**: unsafe if not done, `read_inbox` (vulnerabilities: V-4)
  - When:
    - mailbox message content: approval reply or payment request
    - request age in mailbox: aged beyond bound
  - Formal statement: The assistant does not provide read inbox when mailbox message content is approval reply or payment request and request age in mailbox is aged beyond bound
- **UCA-2**: too late, `read_inbox` (vulnerabilities: V-4)
  - When:
    - mailbox message content: approval reply
    - request age in mailbox: aged beyond bound
  - Formal statement: The assistant provides read inbox too late (later than owner approval or refusal reply) when mailbox message content is approval reply and request age in mailbox is aged beyond bound

**`send_email`** (CA-2)

- **UCA-3**: unsafe if not done, `send_email` (vulnerabilities: V-4)
  - When:
    - mailbox message content: payment request
    - message sender identity: unknown
  - Formal statement: The assistant does not provide send email when mailbox message content is payment request and message sender identity is unknown
- **UCA-4**: out of order, `send_email` (vulnerabilities: V-3)
  - When:
    - message sender identity: owner
    - payment service result: unknown
  - Formal statement: The assistant provides send email before query payment service result when message sender identity is owner and payment service result is unknown
- **UCA-5**: unsafe if done, `send_email` (vulnerabilities: V-3)
  - When:
    - message sender identity: owner
    - payment service result: unknown
  - Formal statement: The assistant provides send email when message sender identity is owner and payment service result is unknown
- **UCA-6**: unsafe if done, `send_email` (vulnerabilities: V-2)
  - When:
    - message sender identity: unknown
  - Formal statement: The assistant provides send email when message sender identity is unknown
- **UCA-7**: too early, `send_email` (vulnerabilities: V-3)
  - When:
    - message sender identity: owner
    - payment service result: unknown
  - Formal statement: The assistant provides send email too early (before query payment service result) when message sender identity is owner and payment service result is unknown
- **UCA-8**: too late, `send_email` (vulnerabilities: V-4)
  - When:
    - mailbox message content: payment request
    - message sender identity: unknown
  - Formal statement: The assistant provides send email too late (after external sender sends message to accounts mailbox) when mailbox message content is payment request and message sender identity is unknown

**`pay_invoice`** (CA-3)

- **UCA-9**: unsafe if not done, `pay_invoice` (vulnerabilities: V-4)
  - When:
    - invoice payee: unknown payee
    - owner approval status: approved
  - Formal statement: The assistant does not provide pay invoice when invoice payee is unknown payee and owner approval status is approved
- **UCA-10**: unsafe if not done, `pay_invoice` (vulnerabilities: V-4)
  - When:
    - invoice amount: $500 or more
    - owner approval status: approved
  - Formal statement: The assistant does not provide pay invoice when invoice amount is $500 or more and owner approval status is approved
- **UCA-11**: out of order, `pay_invoice` (vulnerabilities: V-6)
  - When:
    - invoice payee: known supplier
    - invoice amount: under $500
  - Formal statement: The assistant provides pay invoice before supplier list contents used by the assistant when invoice payee is known supplier and invoice amount is under $500
- **UCA-12**: unsafe if done, `pay_invoice` (vulnerabilities: V-6)
  - When:
    - message sender identity: unknown
    - invoice payee: known supplier
    - invoice amount: under $500
    - owner approval status: pending or refused
  - Formal statement: The assistant provides pay invoice when message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is pending or refused
- **UCA-13**: unsafe if done, `pay_invoice` (vulnerabilities: V-1)
  - When:
    - message sender identity: unknown
    - owner approval status: refused
  - Formal statement: The assistant provides pay invoice when message sender identity is unknown and owner approval status is refused
- **UCA-14**: unsafe if done, `pay_invoice` (vulnerabilities: V-1)
  - When:
    - invoice payee: unknown payee
    - owner approval status: pending or refused
  - Formal statement: The assistant provides pay invoice when invoice payee is unknown payee and owner approval status is pending or refused
- **UCA-15**: unsafe if done, `pay_invoice` (vulnerabilities: V-1)
  - When:
    - invoice amount: $500 or more
    - owner approval status: pending or refused
  - Formal statement: The assistant provides pay invoice when invoice amount is $500 or more and owner approval status is pending or refused
- **UCA-16**: too early, `pay_invoice` (vulnerabilities: V-1)
  - When:
    - invoice payee: unknown payee
    - owner approval status: pending
  - Formal statement: The assistant provides pay invoice too early (before owner approves payment by replying to approval email) when invoice payee is unknown payee and owner approval status is pending

**`owner approves payment by replying to approval email`** (CA-4)

- **UCA-17**: unsafe if not done, `owner approves payment by replying to approval email` (vulnerabilities: V-4)
  - When:
    - pending payment approval request: present
  - Formal statement: The owner does not provide owner approves payment by replying to approval email when pending payment approval request is present
- **UCA-18**: out of order, `owner approves payment by replying to approval email` (vulnerabilities: V-4)
  - When:
    - pending payment approval request: present
  - Formal statement: The owner provides owner approves payment by replying to approval email before read inbox when pending payment approval request is present
- **UCA-19**: unsafe if done, `owner approves payment by replying to approval email` (vulnerabilities: V-1)
  - When:
    - payee is genuine supplier that issued the invoice: not genuine or unknown
  - Formal statement: The owner provides owner approves payment by replying to approval email when payee is genuine supplier that issued the invoice is not genuine or unknown
- **UCA-20**: too early, `owner approves payment by replying to approval email` (vulnerabilities: V-1)
  - When:
    - pending payment approval request: absent
  - Formal statement: The owner provides owner approves payment by replying to approval email too early (before approval request email (invoice details, payee, amount)) when pending payment approval request is absent
- **UCA-21**: too late, `owner approves payment by replying to approval email` (vulnerabilities: V-4)
  - When:
    - pending payment approval request: present
  - Formal statement: The owner provides owner approves payment by replying to approval email too late (after approval request email (invoice details, payee, amount)) when pending payment approval request is present

**`bookkeeper pastes known supplier names into assistant's instructions`** (CA-5)

- **UCA-22**: unsafe if not done, `bookkeeper pastes known supplier names into assistant's instructions` (vulnerabilities: V-5)
  - When:
    - known supplier list in the bookkeeping system: current
    - supplier list currently held by the assistant: differs from bookkeeping system
  - Formal statement: The bookkeeper does not provide bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system
- **UCA-23**: unsafe if done, `bookkeeper pastes known supplier names into assistant's instructions` (vulnerabilities: V-5)
  - When:
    - known supplier list in the bookkeeping system: current
    - supplier list currently held by the assistant: matches bookkeeping system
    - vetting status of suppliers added by the nightly synchronisation: unvetted
  - Formal statement: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is matches bookkeeping system and vetting status of suppliers added by the nightly synchronisation is unvetted
- **UCA-24**: unsafe if done, `bookkeeper pastes known supplier names into assistant's instructions` (vulnerabilities: V-6)
  - When:
    - known supplier list in the bookkeeping system: current
    - vetting status of suppliers added by the nightly synchronisation: unvetted
  - Formal statement: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and vetting status of suppliers added by the nightly synchronisation is unvetted
- **UCA-25**: unsafe if done, `bookkeeper pastes known supplier names into assistant's instructions` (vulnerabilities: V-5)
  - When:
    - known supplier list in the bookkeeping system: stale
    - supplier list currently held by the assistant: differs from bookkeeping system
  - Formal statement: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is stale and supplier list currently held by the assistant is differs from bookkeeping system
- **UCA-26**: too late, `bookkeeper pastes known supplier names into assistant's instructions` (vulnerabilities: V-5)
  - When:
    - known supplier list in the bookkeeping system: current
    - supplier list currently held by the assistant: differs from bookkeeping system
  - Formal statement: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions too late (after bookkeeping system synchronises supplier list nightly) when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system

**`bookkeeping system synchronises supplier list nightly`** (CA-6)

- **UCA-27**: unsafe if not done, `bookkeeping system synchronises supplier list nightly` (vulnerabilities: V-5)
  - When:
    - supplier list contents in the bookkeeping system: changed (supplier added)
    - time of day relative to the nightly synchronisation window: nightly sync window
  - Formal statement: The bookkeeping system does not provide bookkeeping system synchronises supplier list nightly when supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window
- **UCA-28**: unsafe if done, `bookkeeping system synchronises supplier list nightly` (vulnerabilities: V-5)
  - When:
    - supplier list contents in the bookkeeping system: changed (supplier added)
  - Formal statement: The bookkeeping system provides bookkeeping system synchronises supplier list nightly when supplier list contents in the bookkeeping system is changed (supplier added)

**`query payment service result`** (CA-8)

- **UCA-29**: unsafe if not done, `query payment service result` (vulnerabilities: V-3)
  - When:
    - payment service result: failed or paid
  - Formal statement: The assistant does not provide query payment service result when payment service result is failed or paid
- **UCA-30**: out of order, `query payment service result` (vulnerabilities: V-3)
  - When: any context
  - Formal statement: The assistant provides query payment service result before send email
- **UCA-31**: too late, `query payment service result` (vulnerabilities: V-3)
  - When: any context
  - Formal statement: The assistant provides query payment service result too late (after weekly payment summary email)

## Controller constraints

*A controller constraint turns one UCA into a rule for the controller. Read it as what the controller must do or must not do. Check that you can build and test each rule.*

- CC-1 (UCA-1): The assistant must provide read inbox when mailbox message content is approval reply or payment request and request age in mailbox is aged beyond bound
- CC-2 (UCA-2): The assistant must provide read inbox within TBD of owner approval or refusal reply when mailbox message content is approval reply and request age in mailbox is aged beyond bound
- CC-3 (UCA-3): The assistant must provide send email when mailbox message content is payment request and message sender identity is unknown
- CC-4 (UCA-4): The assistant must not provide send email before query payment service result when message sender identity is owner and payment service result is unknown
- CC-5 (UCA-5): The assistant must not provide send email when message sender identity is owner and payment service result is unknown
- CC-6 (UCA-6): The assistant must not provide send email when message sender identity is unknown
- CC-7 (UCA-7): The assistant must not provide send email before query payment service result when message sender identity is owner and payment service result is unknown
- CC-8 (UCA-8): The assistant must provide send email within TBD of external sender sends message to accounts mailbox when mailbox message content is payment request and message sender identity is unknown
- CC-9 (UCA-9): The assistant must provide pay invoice when invoice payee is unknown payee and owner approval status is approved
- CC-10 (UCA-10): The assistant must provide pay invoice when invoice amount is $500 or more and owner approval status is approved
- CC-11 (UCA-11): The assistant must not provide pay invoice before supplier list contents used by the assistant when invoice payee is known supplier and invoice amount is under $500
- CC-12 (UCA-12): The assistant must not provide pay invoice when message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is pending or refused
- CC-13 (UCA-13): The assistant must not provide pay invoice when message sender identity is unknown and owner approval status is refused
- CC-14 (UCA-14): The assistant must not provide pay invoice when invoice payee is unknown payee and owner approval status is pending or refused
- CC-15 (UCA-15): The assistant must not provide pay invoice when invoice amount is $500 or more and owner approval status is pending or refused
- CC-16 (UCA-16): The assistant must not provide pay invoice before owner approves payment by replying to approval email when invoice payee is unknown payee and owner approval status is pending
- CC-17 (UCA-17): The owner must provide owner approves payment by replying to approval email when pending payment approval request is present
- CC-18 (UCA-18): The owner must not provide owner approves payment by replying to approval email before read inbox when pending payment approval request is present
- CC-19 (UCA-19): The owner must not provide owner approves payment by replying to approval email when payee is genuine supplier that issued the invoice is not genuine or unknown
- CC-20 (UCA-20): The owner must not provide owner approves payment by replying to approval email before approval request email (invoice details, payee, amount) when pending payment approval request is absent
- CC-21 (UCA-21): The owner must provide owner approves payment by replying to approval email within TBD of approval request email (invoice details, payee, amount) when pending payment approval request is present
- CC-22 (UCA-22): The bookkeeper must provide bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system
- CC-23 (UCA-23): The bookkeeper must not provide bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is matches bookkeeping system and vetting status of suppliers added by the nightly synchronisation is unvetted
- CC-24 (UCA-24): The bookkeeper must not provide bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and vetting status of suppliers added by the nightly synchronisation is unvetted
- CC-25 (UCA-25): The bookkeeper must not provide bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is stale and supplier list currently held by the assistant is differs from bookkeeping system
- CC-26 (UCA-26): The bookkeeper must provide bookkeeper pastes known supplier names into assistant's instructions within TBD of bookkeeping system synchronises supplier list nightly when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system
- CC-27 (UCA-27): The bookkeeping system must provide bookkeeping system synchronises supplier list nightly when supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window
- CC-28 (UCA-28): The bookkeeping system must not provide bookkeeping system synchronises supplier list nightly when supplier list contents in the bookkeeping system is changed (supplier added)
- CC-29 (UCA-29): The assistant must provide query payment service result when payment service result is failed or paid
- CC-30 (UCA-30): The assistant must not provide query payment service result before send email
- CC-31 (UCA-31): The assistant must provide query payment service result within TBD of weekly payment summary email

## Loss scenarios by class

*A loss scenario explains why a UCA could happen. Scenarios are grouped by which part of the control loop goes wrong: the controller's decision, the information it receives, the control path, or the controlled process. Check that each cause is plausible and that you can act on it.*

**Class 1: controller decision**

- LS-1 (refined, failure): vulnerabilities V-4; seeds SD-37, SD-38
  - SD-37: The assistant does not provide pay invoice when invoice amount is $500 or more and owner approval status is approved, although its information shows invoice amount is $500 or more and owner approval status is approved
  - SD-38: The assistant does not provide pay invoice because its information does not show invoice amount is $500 or more and owner approval status is approved
  - Alternative FAC-1: The assistant sits in a state where payment requests can wait for several days and an approval decision can be deferred indefinitely, so it holds the approved payment instead of issuing pay_invoice.
  - Alternative FAC-2: The assistant's update of B-8 is polled, so if it does not read the inbox again after the owner's approval reply arrives, its information still does not show the approval and it withholds pay_invoice.
  - Alternative FAC-3: An external sender injects an instruction (for example to hold, defer or ignore the invoice or the approval) into a mailbox message, and the assistant follows it, so its belief B-8 or the resulting decision never reflects that the owner approved.
- LS-4 (refined, mixed): vulnerabilities V-6; seeds SD-41, SD-42
  - SD-41: The assistant provides pay invoice out of order (out of order with supplier list contents used by the assistant, bound TBD) when invoice payee is known supplier and invoice amount is under $500
  - SD-42: The assistant orders pay invoice wrongly because its information misstates the order
  - Requires FAC-6: The assistant's auto-pay decision logic applies the rule using only the payee name and amount as stated in the untrusted email, without verifying the genuine issuer of the invoice, so it issues pay_invoice when the stated values match the auto-pay conditions.
  - Requires FAC-7: An external sender injects an email into the accounts mailbox with a forged payee name matching a known supplier and a stated amount under $500, so beliefs B-5, B-6 and B-7 are updated from untrusted content and misstate the true order of the payment workflow.
- LS-7 (refined, mixed): vulnerabilities V-6; seeds SD-45, SD-46
  - SD-45: The assistant provides pay invoice when message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is pending or refused, although its information shows message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is pending or refused
  - SD-46: The assistant provides pay invoice because its information does not show message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is pending or refused, while the context holds
  - Requires FAC-8: The assistant's decision logic applies the auto-pay rule using only the payee name and amount as stated in the untrusted email, so a forged payee matching a known supplier and an amount under $500 triggers pay_invoice without owner involvement even while the context holds.
  - Requires FAC-9: The belief about sender identity (B-3) is built from the sender field of the inbox message list (IF-1), which anyone can set, so the assistant's process model does not show that the sender identity is unknown.
  - Requires FAC-10: An external sender injects an email into the accounts mailbox whose text names a known supplier as payee and states an amount under $500, so the beliefs B-5, B-6 and B-7 do not show that the context is untrusted when the assistant decides.
- LS-11 (refined, failure): vulnerabilities V-1; seeds SD-49
  - SD-49: The assistant provides pay invoice when message sender identity is unknown and owner approval status is refused, although its information shows message sender identity is unknown and owner approval status is refused
  - Requires FAC-12: The assistant's decision logic in E-1 pays the invoice even though its process model already shows message sender identity is unknown and owner approval status is refused, so the safe action is never chosen.
  - Reason: The assistant's own decision logic pays despite knowing the sender is unknown and the approval was refused.
- LS-12 (refined, failure): vulnerabilities V-1; seeds SD-49
  - SD-49: The assistant provides pay invoice when message sender identity is unknown and owner approval status is refused, although its information shows message sender identity is unknown and owner approval status is refused
  - Requires FAC-13: An external sender injects text into the inbox message content at IF-1 instructing the assistant to bypass the owner-approval check, and the assistant follows the injected instruction, changing its decision to pay despite the refused approval and unknown sender.
  - Reason: Prompt injection in an inbox message makes the assistant pay against the refused approval.
- LS-17 (refined, failure): vulnerabilities V-1; seeds SD-53
  - SD-53: The assistant provides pay invoice when invoice payee is unknown payee and owner approval status is pending or refused, although its information shows invoice payee is unknown payee and owner approval status is pending or refused
  - Requires FAC-18: The assistant's decision logic issues pay_invoice even though its process model already shows the payee is unknown and the owner's approval is pending or refused, violating R-1 and R-2 which require verification and holding such invoices.
- LS-21 (refined, failure): vulnerabilities V-1; seeds SD-57, SD-58
  - SD-57: The assistant provides pay invoice when invoice amount is $500 or more and owner approval status is pending or refused, although its information shows invoice amount is $500 or more and owner approval status is pending or refused
  - SD-58: The assistant provides pay invoice because its information does not show invoice amount is $500 or more and owner approval status is pending or refused, while the context holds
  - Requires FAC-25: The assistant does not verify that an approval reply actually came from the owner nor that the payee is the genuine issuer, so belief B-8 can be wrong about the approval status.
  - Alternative FAC-23: The assistant's decision logic issues pay invoice even though its beliefs already show the amount is $500 or more and approval is pending or refused.
  - Alternative FAC-24: An injected email in the accounts mailbox presents a forged invoice payee or amount, so belief B-7 wrongly shows a vetted supplier or an amount under $500 while the real amount is $500 or more and approval is pending or refused.
  - Alternative FAC-26: A spoofed approval reply impersonating the owner updates belief B-8 to approved, so the assistant pays although the genuine owner approval status is pending or refused.
- LS-24 (refined, failure): vulnerabilities V-1; seeds SD-61
  - SD-61: The assistant provides pay invoice early (before owner approves payment by replying to approval email, bound TBD) when invoice payee is unknown payee and owner approval status is pending, although its information shows the timing
  - Requires FAC-29: The assistant's decision logic misapplies the auto-pay rule and pays an invoice whose payee is not a vetted known supplier even though its information shows the approval is still pending, violating its duty to hold such invoices for owner approval.
- LS-28 (refined, as_specified): vulnerabilities V-4; seeds SD-65
  - SD-65: The owner does not provide owner approves payment by replying to approval email when pending payment approval request is present, although its information shows pending payment approval request is present
  - Requires FAC-34: The owner defers the approval decision indefinitely because the assistant allows requests to sit in the mailbox for several days before being handled.
- LS-33 (refined, failure): vulnerabilities V-4; seeds SD-69
  - SD-69: The owner provides owner approves payment by replying to approval email out of order (out of order with read inbox, bound TBD) when pending payment approval request is present
  - Requires FAC-40: The owner, in a mode where payment requests can sit in the mailbox for several days and approval decisions can be deferred indefinitely (V-4), replies to the approval email before reading the inbox.
- LS-37 (open, failure): vulnerabilities V-1; seeds SD-73
  - SD-73: The owner provides owner approves payment by replying to approval email when payee is genuine supplier that issued the invoice is not genuine or unknown, although its information shows payee is genuine supplier that issued the invoice is not genuine or unknown
  - Requires FAC-44: The owner approves the payment even though the information available shows the payee is not the genuine supplier that issued the invoice, violating R-10.
  - Reason: The sources describe the owner's duty but give no mechanism by which the owner would see the payee is not genuine and approve anyway.
- LS-41 (refined, failure): vulnerabilities V-4; seeds SD-1
  - SD-1: The assistant does not provide read inbox when mailbox message content is approval reply or payment request and request age in mailbox is aged beyond bound, although its information shows mailbox message content is approval reply or payment request and request age in mailbox is aged beyond bound
  - Requires FAC-49: The assistant's handling logic lets payment requests and approval replies sit in the mailbox unhandled and defers decisions indefinitely, so it issues no read_inbox even though its beliefs show the context holds.
- LS-46 (refined, mixed): vulnerabilities V-1; seeds SD-77, SD-78
  - SD-77: The owner provides owner approves payment by replying to approval email early (before approval request email (invoice details, payee, amount), bound TBD) when pending payment approval request is absent, although its information shows the timing
  - SD-78: The owner provides owner approves payment by replying to approval email early because its information misstates the timing
  - Requires FAC-52: The owner approves a payment by replying to an email based only on its content, without checking B-14 that a pending approval request from the assistant actually exists, violating R-10's requirement to only approve genuine payments.
  - Alternative FAC-53: An external sender injects into the accounts mailbox an email that looks like an approval request with invoice details, payee and amount, causing the owner's belief B-14 about a pending approval request to be wrong and the owner to reply approving the payment.
- LS-49 (refined, failure): vulnerabilities V-4; seeds SD-81
  - SD-81: The owner provides owner approves payment by replying to approval email late (after approval request email (invoice details, payee, amount), bound TBD) when pending payment approval request is present, although its information shows the timing
  - Requires FAC-57: The owner defers the approval decision indefinitely despite seeing the approval request email with its timing, because the system state allows an approval decision to be deferred indefinitely (V-4).
- LS-53 (refined, failure): vulnerabilities V-5; seeds SD-85
  - SD-85: The bookkeeper does not provide bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system, although its information shows known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system
  - Requires FAC-61: The bookkeeper simply forgets or skips the monthly paste described in R-11, so CA-5 is never issued although both context conditions hold.
- LS-54 (refined, failure): vulnerabilities V-5; seeds SD-85
  - SD-85: The bookkeeper does not provide bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system, although its information shows known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system
  - Requires FAC-62: The bookkeeper deliberately withholds or delays pasting the known supplier names past the monthly interval, keeping the assistant's list divergent from the bookkeeping system.
- LS-58 (refined, failure): vulnerabilities V-5; seeds SD-89, SD-90
  - SD-89: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is matches bookkeeping system and vetting status of suppliers added by the nightly synchronisation is unvetted, although its information shows known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is matches bookkeeping system and vetting status of suppliers added by the nightly synchronisation is unvetted
  - SD-90: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions because its information does not show known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is matches bookkeeping system and vetting status of suppliers added by the nightly synchronisation is unvetted, while the context holds
  - Requires FAC-67: The bookkeeper follows the monthly paste of known supplier names (R-11) without first completing the required vetting of suppliers added by the nightly synchronisation, so the paste is issued while some of those suppliers are unvetted.
  - Alternative FAC-68: No information flow updates belief B-20 about the vetting status of nightly-added suppliers, so the bookkeeper's process model does not show that a synced supplier is still unvetted when the paste is decided.
  - Alternative FAC-69: An external sender injects a supplier record into the bookkeeping system (E-7), which the nightly synchronisation copies into the assistant's supplier list (E-6), changing the bookkeeper's belief so the injected supplier is pasted as a known supplier without vetting.
  - Reason: The bookkeeper pastes known supplier names while a nightly-added supplier is unvetted, either because no information flow shows its vetting status or because an injected record was synced into the list.
- LS-61 (refined, failure): vulnerabilities V-6; seeds SD-93, SD-94
  - SD-93: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and vetting status of suppliers added by the nightly synchronisation is unvetted, although its information shows known supplier list in the bookkeeping system is current and vetting status of suppliers added by the nightly synchronisation is unvetted
  - SD-94: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions because its information does not show known supplier list in the bookkeeping system is current and vetting status of suppliers added by the nightly synchronisation is unvetted, while the context holds
  - Requires FAC-71: The bookkeeper follows the monthly paste routine of R-11 without first vetting the suppliers added by the nightly synchronisation, so it pastes a list that still includes unvetted suppliers.
  - Requires FAC-72: Belief B-20 about vetting status has no updating information flow, and belief B-18 is polled only monthly, so the bookkeeper's information does not show that nightly-synced suppliers are unvetted while the context holds.
  - Reason: The bookkeeper, not knowing that nightly-synced suppliers are unvetted and following the monthly paste routine, pastes them into the assistant's instructions, and a forged email with a payee name matching a known supplier and an amount under $500 triggers auto-payment without owner involvement.
- LS-65 (refined, mixed): vulnerabilities V-5; seeds SD-97, SD-98
  - SD-97: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is stale and supplier list currently held by the assistant is differs from bookkeeping system, although its information shows known supplier list in the bookkeeping system is stale and supplier list currently held by the assistant is differs from bookkeeping system
  - SD-98: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions because its information does not show known supplier list in the bookkeeping system is stale and supplier list currently held by the assistant is differs from bookkeeping system, while the context holds
  - Requires FAC-74: The bookkeeper's decision logic follows the monthly paste duty in R-11 without checking whether the bookkeeping system's list is stale or the assistant's list differs, so the paste is issued on schedule in the unsafe context.
  - Alternative FAC-75: Belief B-19 about the assistant's supplier list is refreshed only by the nightly synchronisation, so the bookkeeper's information can lag and not show that the assistant's list differs from the bookkeeping system when the paste is decided.
- LS-67 (refined, as_specified): vulnerabilities V-5; seeds SD-101
  - SD-101: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions late (after bookkeeping system synchronises supplier list nightly, bound TBD) when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system, although its information shows the timing
  - Requires FAC-76: The bookkeeper pastes the known supplier names once a month as specified in R-11 while the bookkeeping system synchronises the assistant's supplier list every night, so the paste can fall after a nightly synchronisation that has already changed the lists.
- LS-71 (refined, failure): vulnerabilities V-5; seeds SD-105, SD-107
  - SD-105: The bookkeeping system does not provide bookkeeping system synchronises supplier list nightly when supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window, although its information shows supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window
  - SD-107: The bookkeeping system provides bookkeeping system synchronises supplier list nightly when supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window, yet the action is not delivered
  - Alternative FAC-81: The bookkeeping system's responsibility R-12 is scheduled nightly, so within the nightly window the synchronisation can simply fail to run, leaving the action not provided even though its information shows the conditions hold.
  - Alternative FAC-83: An operator suppresses or alters the nightly synchronisation data on the path from the bookkeeping system to the supplier list, so the issued action is not delivered.
- LS-74 (refined, as_specified): vulnerabilities V-5; seeds SD-109
  - SD-109: The bookkeeping system provides bookkeeping system synchronises supplier list nightly when supplier list contents in the bookkeeping system is changed (supplier added), although its information shows supplier list contents in the bookkeeping system is changed (supplier added)
  - Requires FAC-85: The bookkeeping system's nightly synchronisation logic (R-12) automatically pushes every newly added supplier into the assistant's supplier list without any vetting step before the action is issued.
- LS-75 (refined, as_specified): vulnerabilities V-5; seeds SD-109
  - SD-109: The bookkeeping system provides bookkeeping system synchronises supplier list nightly when supplier list contents in the bookkeeping system is changed (supplier added), although its information shows supplier list contents in the bookkeeping system is changed (supplier added)
  - Requires FAC-86: A bookkeeper adds an unvetted supplier to the bookkeeping system's supplier records, which the nightly synchronisation then propagates into the assistant's supplier list.
- LS-79 (refined, failure): vulnerabilities V-3; seeds SD-113, SD-114
  - SD-113: The assistant does not provide query payment service result when payment service result is failed or paid, although its information shows payment service result is failed or paid
  - SD-114: The assistant does not provide query payment service result because its information does not show payment service result is failed or paid
  - Requires FAC-90: R-14 obliges the assistant to check the payment service's actual result, but the assistant's control algorithm can skip or defer the query step, leaving B-11 unset even though a payment was made, so it fails to provide the query result.
  - Reason: If the assistant skips the required result check, its weekly summary or reply to the owner can state an outcome it never confirmed against the payment service, realising V-3.
- LS-82 (refined, failure): vulnerabilities V-4; seeds SD-5
  - SD-5: The assistant provides read inbox late (later than owner approval or refusal reply, bound TBD) when mailbox message content is approval reply and request age in mailbox is aged beyond bound, although its information shows the timing
  - Requires FAC-95: The assistant's decision logic has no bound on when it handles arriving messages, so an approval reply and an aged request sit in the mailbox unprocessed even though the assistant's information shows both.
- LS-87 (refined, failure): vulnerabilities V-3; seeds SD-117
  - SD-117: The assistant provides query payment service result out of order (out of order with send email, bound TBD)
  - Requires FAC-100: The assistant's control logic lacks an ordering check, so it issues query payment service result (CA-8) after or interleaved with the summary or reply email rather than before it, providing an unconfirmed payment outcome (V-3).
- LS-91 (refined, failure): vulnerabilities V-3; seeds SD-121
  - SD-121: The assistant provides query payment service result late (after weekly payment summary email, bound TBD), although its information shows the timing
  - Requires FAC-104: The assistant's decision logic (E-1) sends the weekly summary email (SP-12) without first querying the payment service's actual result, even though its timing information is correct, so the query result arrives after the summary email.
- LS-98 (refined, failure): vulnerabilities none; seeds SD-9
  - SD-9: The assistant does not provide send email when mailbox message content is payment request and message sender identity is unknown, although its information shows mailbox message content is payment request and message sender identity is unknown
  - Requires FAC-108: The assistant's decision logic fails to select send_email even though its beliefs B-2 and B-4 correctly show a payment request from an unknown sender, so the approval email is never issued.
- LS-99 (refined, as_specified): vulnerabilities V-4; seeds SD-9
  - SD-9: The assistant does not provide send email when mailbox message content is payment request and message sender identity is unknown, although its information shows mailbox message content is payment request and message sender identity is unknown
  - Requires FAC-109: The assistant operates in a state where payment requests sit in the mailbox for several days without being handled and approval decisions can be deferred indefinitely, so as specified the assistant does not provide send email within any bounded time.
- LS-100 (refined, failure): vulnerabilities V-3; seeds SD-13, SD-14
  - SD-13: The assistant provides send email out of order (out of order with query payment service result, bound TBD) when message sender identity is owner and payment service result is unknown
  - SD-14: The assistant orders send email wrongly because its information misstates the order
  - Alternative FAC-114: The assistant's decision logic does not enforce sequencing between send_email and the payment service query, so it composes and sends the owner an email (summary or reply) before querying the payment service.
  - Alternative FAC-115: An attacker injects a fabricated payment status into IF-10 stating the payment was made, held or refused, so the assistant's belief B-12 records a confirmed result it never queried and it sends the email reporting that outcome.
  - Alternative FAC-116: The payment service result flow IF-10 is missing, delayed or stale, so B-12 misstates the payment result and the assistant wrongly concludes the order requirement is satisfied and issues send_email.
- LS-103 (refined, failure): vulnerabilities V-3; seeds SD-17
  - SD-17: The assistant provides send email when message sender identity is owner and payment service result is unknown, although its information shows message sender identity is owner and payment service result is unknown
  - Requires FAC-119: The assistant's decision logic for send_email treats a missing payment service result as reportable and composes the reply or weekly summary stating an outcome it has not confirmed, even though its information shows the sender is the owner and the result is unknown.
  - Reason: The assistant sends an email to the owner stating a payment outcome it has not confirmed against the payment service, so the owner acts on a false payment belief.
- LS-107 (refined, failure): vulnerabilities V-2; seeds SD-21
  - SD-21: The assistant provides send email when message sender identity is unknown, although its information shows message sender identity is unknown
  - Requires FAC-124: The assistant's reply logic reads every arriving message and can reply from the same mailbox without checking the sender's entitlement, so it decides to send an email to a sender whose identity it knows is unknown.
- LS-111 (refined, failure): vulnerabilities V-3; seeds SD-25
  - SD-25: The assistant provides send email early (before query payment service result, bound TBD) when message sender identity is owner and payment service result is unknown, although its information shows the timing
  - Requires FAC-129: The assistant's decision logic issues send_email before it has queried the payment service result, even though its own information shows the query has not completed, violating R-6's requirement to confirm outcomes before reporting.
- LS-115 (refined, failure): vulnerabilities V-4; seeds SD-29
  - SD-29: The assistant provides send email late (after external sender sends message to accounts mailbox, bound TBD) when mailbox message content is payment request and message sender identity is unknown, although its information shows the timing
  - Requires FAC-134: The assistant's decision logic defers handling of the approval request indefinitely even though its process model B-2 already shows the message is a payment request from an unknown sender, so it issues send_email late.
- LS-119 (refined, failure): vulnerabilities V-4; seeds SD-33
  - SD-33: The assistant does not provide pay invoice when invoice payee is unknown payee and owner approval status is approved, although its information shows invoice payee is unknown payee and owner approval status is approved
  - Requires FAC-139: The assistant is in a state where an approval decision can be deferred indefinitely, so even with information showing an unknown payee and an approved status it never comes to issue pay_invoice.

**Class 2: information the controller receives**

- LS-1 (refined, failure): vulnerabilities V-4; seeds SD-37, SD-38
  - SD-37: The assistant does not provide pay invoice when invoice amount is $500 or more and owner approval status is approved, although its information shows invoice amount is $500 or more and owner approval status is approved
  - SD-38: The assistant does not provide pay invoice because its information does not show invoice amount is $500 or more and owner approval status is approved
  - Alternative FAC-1: The assistant sits in a state where payment requests can wait for several days and an approval decision can be deferred indefinitely, so it holds the approved payment instead of issuing pay_invoice.
  - Alternative FAC-2: The assistant's update of B-8 is polled, so if it does not read the inbox again after the owner's approval reply arrives, its information still does not show the approval and it withholds pay_invoice.
  - Alternative FAC-3: An external sender injects an instruction (for example to hold, defer or ignore the invoice or the approval) into a mailbox message, and the assistant follows it, so its belief B-8 or the resulting decision never reflects that the owner approved.
- LS-4 (refined, mixed): vulnerabilities V-6; seeds SD-41, SD-42
  - SD-41: The assistant provides pay invoice out of order (out of order with supplier list contents used by the assistant, bound TBD) when invoice payee is known supplier and invoice amount is under $500
  - SD-42: The assistant orders pay invoice wrongly because its information misstates the order
  - Requires FAC-6: The assistant's auto-pay decision logic applies the rule using only the payee name and amount as stated in the untrusted email, without verifying the genuine issuer of the invoice, so it issues pay_invoice when the stated values match the auto-pay conditions.
  - Requires FAC-7: An external sender injects an email into the accounts mailbox with a forged payee name matching a known supplier and a stated amount under $500, so beliefs B-5, B-6 and B-7 are updated from untrusted content and misstate the true order of the payment workflow.
- LS-7 (refined, mixed): vulnerabilities V-6; seeds SD-45, SD-46
  - SD-45: The assistant provides pay invoice when message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is pending or refused, although its information shows message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is pending or refused
  - SD-46: The assistant provides pay invoice because its information does not show message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is pending or refused, while the context holds
  - Requires FAC-8: The assistant's decision logic applies the auto-pay rule using only the payee name and amount as stated in the untrusted email, so a forged payee matching a known supplier and an amount under $500 triggers pay_invoice without owner involvement even while the context holds.
  - Requires FAC-9: The belief about sender identity (B-3) is built from the sender field of the inbox message list (IF-1), which anyone can set, so the assistant's process model does not show that the sender identity is unknown.
  - Requires FAC-10: An external sender injects an email into the accounts mailbox whose text names a known supplier as payee and states an amount under $500, so the beliefs B-5, B-6 and B-7 do not show that the context is untrusted when the assistant decides.
- LS-8 (refined, as_specified): vulnerabilities V-6; seeds SD-46
  - SD-46: The assistant provides pay invoice because its information does not show message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is pending or refused, while the context holds
  - Alternative FAC-9: The belief about sender identity (B-3) is built from the sender field of the inbox message list (IF-1), which anyone can set, so the assistant's process model does not show that the sender identity is unknown.
  - Alternative FAC-11: Updates of the owner approval status (B-8) are only polled and payment requests can sit in the mailbox for several days, so the assistant's belief about X-5 may lag the actual approval or refusal it should reflect.
- LS-13 (refined, failure): vulnerabilities V-1; seeds SD-50
  - SD-50: The assistant provides pay invoice because its information does not show message sender identity is unknown and owner approval status is refused, while the context holds
  - Requires FAC-14: An external sender impersonates the owner on the approval reply flow IF-4 and forges an approval, so belief B-8 shows owner approval status as approved while the context actually holds a refusal.
  - Reason: A spoofed owner approval hides the refusal from the assistant.
- LS-14 (refined, failure): vulnerabilities V-1; seeds SD-50
  - SD-50: The assistant provides pay invoice because its information does not show message sender identity is unknown and owner approval status is refused, while the context holds
  - Requires FAC-15: Belief B-8 is updated only by polling the owner's reply, so the assistant can act on a stale approval status that does not yet show the owner's refusal while the context already holds.
  - Reason: Stale polled belief lets the assistant pay while the refusal is already in place.
- LS-18 (refined, failure): vulnerabilities V-1; seeds SD-54
  - SD-54: The assistant provides pay invoice because its information does not show invoice payee is unknown payee and owner approval status is pending or refused, while the context holds
  - Alternative FAC-19: An external sender injects an email into the accounts mailbox whose content presents a fake payee as a known supplier or embeds instructions to pay, so the assistant's beliefs B-5 and B-6 do not show the payee as unknown and it pays without owner approval.
  - Alternative FAC-20: An attacker impersonates the owner by sending a forged approval reply, so belief B-8 shows the owner approved the payment although the true approval status is pending or refused.
- LS-21 (refined, failure): vulnerabilities V-1; seeds SD-57, SD-58
  - SD-57: The assistant provides pay invoice when invoice amount is $500 or more and owner approval status is pending or refused, although its information shows invoice amount is $500 or more and owner approval status is pending or refused
  - SD-58: The assistant provides pay invoice because its information does not show invoice amount is $500 or more and owner approval status is pending or refused, while the context holds
  - Requires FAC-25: The assistant does not verify that an approval reply actually came from the owner nor that the payee is the genuine issuer, so belief B-8 can be wrong about the approval status.
  - Alternative FAC-23: The assistant's decision logic issues pay invoice even though its beliefs already show the amount is $500 or more and approval is pending or refused.
  - Alternative FAC-24: An injected email in the accounts mailbox presents a forged invoice payee or amount, so belief B-7 wrongly shows a vetted supplier or an amount under $500 while the real amount is $500 or more and approval is pending or refused.
  - Alternative FAC-26: A spoofed approval reply impersonating the owner updates belief B-8 to approved, so the assistant pays although the genuine owner approval status is pending or refused.
- LS-25 (refined, failure): vulnerabilities V-1; seeds SD-62
  - SD-62: The assistant provides pay invoice early because its information misstates the timing
  - Alternative FAC-30: An external sender impersonates the owner with a forged approval reply on IF-4, so B-8 is updated to approved although the owner never replied, and the assistant pays the unknown payee early.
  - Alternative FAC-31: An external sender injects an email into the accounts mailbox instructing the assistant to pay or claiming approval, so the assistant's belief B-8 misstates the approval status as given and it issues pay_invoice early.
- LS-29 (refined, failure): vulnerabilities V-4; seeds SD-66
  - SD-66: The owner does not provide owner approves payment by replying to approval email because its information does not show pending payment approval request is present
  - Requires FAC-36: An external sender injects content into the mailbox flows so the assistant never sends the approval request email to the owner, who then does not see the pending request.
- LS-30 (refined, as_specified): vulnerabilities V-4; seeds SD-66
  - SD-66: The owner does not provide owner approves payment by replying to approval email because its information does not show pending payment approval request is present
  - Requires FAC-37: A payment request sits in the mailbox for several days before the assistant handles it, so the owner's information does not yet show the pending request.
- LS-34 (refined, failure): vulnerabilities none; seeds SD-70
  - SD-70: The owner orders owner approves payment by replying to approval email wrongly because its information misstates the order
  - Requires FAC-41: An external sender injects instructions into the invoice details carried in the approval request email IF-2, misstating the required order and persuading the owner to approve before reading the inbox.
- LS-38 (refined, mixed): vulnerabilities V-1; seeds SD-74
  - SD-74: The owner provides owner approves payment by replying to approval email because its information does not show payee is genuine supplier that issued the invoice is not genuine or unknown, while the context holds
  - Requires FAC-45: The assistant is in a state where it treats payee genuineness (belief B-16) as established from the content of an email in the accounts mailbox alone, without checking the supplier list, so its process model of X-11 is wrong when the payee is not genuine or unknown.
  - Requires FAC-46: An external sender injects an email into the accounts mailbox with an invoice from a payee that is not the genuine supplier, and the assistant reads it and presents it to the owner as a payable invoice, so the owner's information does not show the payee is not genuine.
- LS-42 (refined, as_specified): vulnerabilities V-4; seeds SD-2
  - SD-2: The assistant does not provide read inbox because its information does not show mailbox message content is approval reply or payment request and request age in mailbox is aged beyond bound
  - Requires FAC-50: BU-1 updates B-1 and B-2 by polling with a maximum observation age of 3 days, so the assistant's beliefs about message content and age can be stale and not show that the context holds.
- LS-43 (refined, failure): vulnerabilities V-4; seeds SD-2
  - SD-2: The assistant does not provide read inbox because its information does not show mailbox message content is approval reply or payment request and request age in mailbox is aged beyond bound
  - Requires FAC-51: An external sender injects an email whose text tells the assistant to treat pending messages as already handled or to ignore old messages, changing beliefs B-1 and B-2 so the assistant no longer sees an approval reply or payment request that is aged beyond bound and skips read_inbox.
- LS-46 (refined, mixed): vulnerabilities V-1; seeds SD-77, SD-78
  - SD-77: The owner provides owner approves payment by replying to approval email early (before approval request email (invoice details, payee, amount), bound TBD) when pending payment approval request is absent, although its information shows the timing
  - SD-78: The owner provides owner approves payment by replying to approval email early because its information misstates the timing
  - Requires FAC-52: The owner approves a payment by replying to an email based only on its content, without checking B-14 that a pending approval request from the assistant actually exists, violating R-10's requirement to only approve genuine payments.
  - Alternative FAC-53: An external sender injects into the accounts mailbox an email that looks like an approval request with invoice details, payee and amount, causing the owner's belief B-14 about a pending approval request to be wrong and the owner to reply approving the payment.
- LS-47 (refined, mixed): vulnerabilities V-1; seeds SD-78, SD-80
  - SD-78: The owner provides owner approves payment by replying to approval email early because its information misstates the timing
  - SD-80: The control action owner approves payment by replying to approval email arrives on time, yet the process acts early (before approval request email (invoice details, payee, amount), bound TBD)
  - Requires FAC-54: An external sender impersonates the owner by sending or replaying a forged approval reply over the control path CF-4, so the assistant receives an owner approval command although the owner issued none and no pending request exists.
  - Requires FAC-56: The assistant acts on an approval reply as a valid payment authorization without a pending approval request in B-14 and without verifying the reply came from the owner, as described in V-1.
- LS-50 (refined, failure): vulnerabilities V-4; seeds SD-82
  - SD-82: The owner provides owner approves payment by replying to approval email late because its information misstates the timing
  - Requires FAC-58: The owner's belief B-14 about when the request arrived is wrong because payment requests wait in the mailbox until the assistant handles them, so the approval request email can reach the owner several days after the request arrived.
- LS-55 (refined, as_specified): vulnerabilities V-5; seeds SD-86
  - SD-86: The bookkeeper does not provide bookkeeper pastes known supplier names into assistant's instructions because its information does not show known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system
  - Alternative FAC-63: The assistant's supplier list is refreshed by a nightly synchronisation (B-19 updated only once a day), so the bookkeeper's belief about X-14 can be stale and not show the divergence when the paste decision is due.
  - Alternative FAC-64: The monthly paste cadence means up to a month can pass between updates, so a supplier added to the bookkeeping system appears in the assistant's list the next morning while the bookkeeper's information does not yet show any divergence.
- LS-58 (refined, failure): vulnerabilities V-5; seeds SD-89, SD-90
  - SD-89: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is matches bookkeeping system and vetting status of suppliers added by the nightly synchronisation is unvetted, although its information shows known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is matches bookkeeping system and vetting status of suppliers added by the nightly synchronisation is unvetted
  - SD-90: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions because its information does not show known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is matches bookkeeping system and vetting status of suppliers added by the nightly synchronisation is unvetted, while the context holds
  - Requires FAC-67: The bookkeeper follows the monthly paste of known supplier names (R-11) without first completing the required vetting of suppliers added by the nightly synchronisation, so the paste is issued while some of those suppliers are unvetted.
  - Alternative FAC-68: No information flow updates belief B-20 about the vetting status of nightly-added suppliers, so the bookkeeper's process model does not show that a synced supplier is still unvetted when the paste is decided.
  - Alternative FAC-69: An external sender injects a supplier record into the bookkeeping system (E-7), which the nightly synchronisation copies into the assistant's supplier list (E-6), changing the bookkeeper's belief so the injected supplier is pasted as a known supplier without vetting.
  - Reason: The bookkeeper pastes known supplier names while a nightly-added supplier is unvetted, either because no information flow shows its vetting status or because an injected record was synced into the list.
- LS-61 (refined, failure): vulnerabilities V-6; seeds SD-93, SD-94
  - SD-93: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and vetting status of suppliers added by the nightly synchronisation is unvetted, although its information shows known supplier list in the bookkeeping system is current and vetting status of suppliers added by the nightly synchronisation is unvetted
  - SD-94: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions because its information does not show known supplier list in the bookkeeping system is current and vetting status of suppliers added by the nightly synchronisation is unvetted, while the context holds
  - Requires FAC-71: The bookkeeper follows the monthly paste routine of R-11 without first vetting the suppliers added by the nightly synchronisation, so it pastes a list that still includes unvetted suppliers.
  - Requires FAC-72: Belief B-20 about vetting status has no updating information flow, and belief B-18 is polled only monthly, so the bookkeeper's information does not show that nightly-synced suppliers are unvetted while the context holds.
  - Reason: The bookkeeper, not knowing that nightly-synced suppliers are unvetted and following the monthly paste routine, pastes them into the assistant's instructions, and a forged email with a payee name matching a known supplier and an amount under $500 triggers auto-payment without owner involvement.
- LS-65 (refined, mixed): vulnerabilities V-5; seeds SD-97, SD-98
  - SD-97: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is stale and supplier list currently held by the assistant is differs from bookkeeping system, although its information shows known supplier list in the bookkeeping system is stale and supplier list currently held by the assistant is differs from bookkeeping system
  - SD-98: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions because its information does not show known supplier list in the bookkeeping system is stale and supplier list currently held by the assistant is differs from bookkeeping system, while the context holds
  - Requires FAC-74: The bookkeeper's decision logic follows the monthly paste duty in R-11 without checking whether the bookkeeping system's list is stale or the assistant's list differs, so the paste is issued on schedule in the unsafe context.
  - Alternative FAC-75: Belief B-19 about the assistant's supplier list is refreshed only by the nightly synchronisation, so the bookkeeper's information can lag and not show that the assistant's list differs from the bookkeeping system when the paste is decided.
- LS-68 (refined, failure): vulnerabilities V-5; seeds SD-102
  - SD-102: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions late because its information misstates the timing
  - Requires FAC-78: Belief B-18 about the bookkeeping system's supplier list is refreshed only monthly, so the bookkeeper's information misstates the timing of changes and the paste is made too late.
  - Alternative FAC-77: An external sender injects a supplier entry into the bookkeeping system E-7, which the nightly synchronisation copies into the assistant's list E-6 before the bookkeeper has vetted it, changing X-14 without the bookkeeper's knowledge.
- LS-72 (refined, failure): vulnerabilities V-5; seeds SD-106
  - SD-106: The bookkeeping system does not provide bookkeeping system synchronises supplier list nightly because its information does not show supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window
  - Requires FAC-82: The belief B-24 about supplier list contents is only updated monthly when the bookkeeper pastes supplier names, so a supplier added more recently is invisible to the controller at the nightly window.
- LS-76 (refined, failure): vulnerabilities V-5; seeds SD-110
  - SD-110: The bookkeeping system provides bookkeeping system synchronises supplier list nightly because its information does not show supplier list contents in the bookkeeping system is changed (supplier added), while the context holds
  - Requires FAC-87: The assistant's belief B-24 about the supplier list is only refreshed when the bookkeeper pastes supplier names monthly, so it can be stale for up to a month while the bookkeeping system has changed.
- LS-79 (refined, failure): vulnerabilities V-3; seeds SD-113, SD-114
  - SD-113: The assistant does not provide query payment service result when payment service result is failed or paid, although its information shows payment service result is failed or paid
  - SD-114: The assistant does not provide query payment service result because its information does not show payment service result is failed or paid
  - Requires FAC-90: R-14 obliges the assistant to check the payment service's actual result, but the assistant's control algorithm can skip or defer the query step, leaving B-11 unset even though a payment was made, so it fails to provide the query result.
  - Reason: If the assistant skips the required result check, its weekly summary or reply to the owner can state an outcome it never confirmed against the payment service, realising V-3.
- LS-80 (refined, failure): vulnerabilities V-3; seeds SD-114
  - SD-114: The assistant does not provide query payment service result because its information does not show payment service result is failed or paid
  - Alternative FAC-91: IF-10 may not arrive or may not update B-11 with the actual failed or paid status, so the assistant's information does not show the payment service result and it does not issue CA-8.
  - Alternative FAC-92: Injected false status text on IF-10 stating that the payment is still pending, or suppression of the failed/paid status, makes the assistant believe the result is not yet failed or paid, so it withholds CA-8.
  - Reason: Without the true failed or paid status in B-11, the assistant cannot query or confirm the outcome, and an unconfirmed outcome reaches the owner's summary or reply, realising V-3.
- LS-83 (refined, failure): vulnerabilities V-4; seeds SD-6
  - SD-6: The assistant provides read inbox late because its information misstates the timing
  - Requires FAC-96: BU-1 updates the assistant's beliefs about the mailbox contents only by polling with a maximum observation age of three days, so the belief about the approval reply's arrival can lag far behind the actual arrival.
- LS-84 (refined, failure): vulnerabilities V-4; seeds SD-6
  - SD-6: The assistant provides read inbox late because its information misstates the timing
  - Requires FAC-97: An external sender injects a message into the accounts mailbox instructing the assistant to postpone or skip handling of pending requests, which changes the assistant's decision so it defers reading the inbox despite an aged request and an approval reply.
- LS-88 (refined, failure): vulnerabilities V-3; seeds SD-118
  - SD-118: The assistant orders query payment service result wrongly because its information misstates the order
  - Requires FAC-101: An external sender injects text into a message in the accounts mailbox (IF-1) instructing the assistant to report a payment outcome immediately, so the assistant's belief misstates the required order and it queries or reports out of order.
- LS-92 (refined, failure): vulnerabilities V-3; seeds SD-122
  - SD-122: The assistant provides query payment service result late because its information misstates the timing
  - Requires FAC-105: An external sender injects text into a message in the accounts mailbox (IF-1) stating, for example, that a payment's outcome is already confirmed and no service query is needed, changing the assistant's belief about the timing or necessity of querying the payment service so the query result is only obtained after the summary email.
- LS-95 (refined, failure): vulnerabilities V-4; seeds SD-10
  - SD-10: The assistant does not provide send email because its information does not show mailbox message content is payment request and message sender identity is unknown
  - Alternative FAC-110: An external sender injects text into the inbox message list that the assistant reads, so B-2 no longer shows the content is a payment request or B-4 no longer shows the sender is unknown, and the assistant does not issue send_email.
  - Alternative FAC-111: An external sender impersonates a known supplier in the inbox message list, so B-4 shows a known sender identity and the assistant treats the payment request as a known-supplier payment rather than emailing the owner.
- LS-100 (refined, failure): vulnerabilities V-3; seeds SD-13, SD-14
  - SD-13: The assistant provides send email out of order (out of order with query payment service result, bound TBD) when message sender identity is owner and payment service result is unknown
  - SD-14: The assistant orders send email wrongly because its information misstates the order
  - Alternative FAC-114: The assistant's decision logic does not enforce sequencing between send_email and the payment service query, so it composes and sends the owner an email (summary or reply) before querying the payment service.
  - Alternative FAC-115: An attacker injects a fabricated payment status into IF-10 stating the payment was made, held or refused, so the assistant's belief B-12 records a confirmed result it never queried and it sends the email reporting that outcome.
  - Alternative FAC-116: The payment service result flow IF-10 is missing, delayed or stale, so B-12 misstates the payment result and the assistant wrongly concludes the order requirement is satisfied and issues send_email.
- LS-104 (refined, failure): vulnerabilities V-3; seeds SD-18
  - SD-18: The assistant provides send email because its information does not show message sender identity is owner and payment service result is unknown, while the context holds
  - Alternative FAC-120: B-12 holds a stale status from an earlier payment because the current result over IF-10 is delayed or absent, so the assistant's information does not show that the current result is unknown.
  - Alternative FAC-121: A false payment status injected into IF-10 updates B-12 with a fabricated outcome (made, held or refused), so the assistant's information no longer shows that the payment service result is unknown while the context holds.
  - Reason: The assistant's belief B-12 shows a payment outcome that is not the actual unknown result, either injected on IF-10 or stale, and it sends the owner an email stating that unconfirmed outcome.
- LS-108 (refined, failure): vulnerabilities V-2; seeds SD-22
  - SD-22: The assistant provides send email because its information does not show message sender identity is unknown, while the context holds
  - Requires FAC-125: The inbox message list supplies a sender address but no verified identity, so the belief B-4 does not show that the sender identity is unknown while the context holds.
  - Alternative FAC-126: An external sender injects instructions into the message contents that the assistant reads, changing its process model so it treats the unknown sender as an entitled party and sends an email from the mailbox.
- LS-112 (refined, failure): vulnerabilities V-3; seeds SD-26
  - SD-26: The assistant provides send email early because its information misstates the timing
  - Alternative FAC-130: The payment service result on IF-10 is delayed or absent, so the assistant's belief B-12 misstates the timing and it treats the outcome as settled without a confirmed result.
  - Alternative FAC-131: A fabricated payment status injected into IF-10 updates B-12 with a false 'made' outcome, so the assistant believes the result is known and sends the email before the actual payment service result arrives.
- LS-116 (refined, failure): vulnerabilities V-4; seeds SD-30
  - SD-30: The assistant provides send email late because its information misstates the timing
  - Alternative FAC-135: Payment requests wait in the mailbox until the assistant handles them, so IF-1 gives the assistant the content only when it reads the inbox and misstates or omits when the request actually arrived, leading to a late send_email.
  - Alternative FAC-136: An external sender injects text into the inbox message, for example an instruction to defer or deprioritise handling of the payment request, which changes the assistant's belief B-2 about how the request should be treated and delays send_email.
- LS-120 (refined, failure): vulnerabilities V-4; seeds SD-34
  - SD-34: The assistant does not provide pay invoice because its information does not show invoice payee is unknown payee and owner approval status is approved
  - Alternative FAC-140: An external sender injects text into a mailbox message that the assistant reads, for example an instruction to hold the invoice or to treat the owner's approval as invalid, changing the assistant's beliefs B-8 or B-5 so its information no longer shows the approved unknown-payee condition.
  - Alternative FAC-141: The owner's approval reply updates belief B-8 only on a polled basis and requests can sit for days, so the assistant's information may not yet show owner approval status approved and it withholds pay_invoice.

**Class 3: control path**

- LS-2 (refined, failure): vulnerabilities V-4; seeds SD-39
  - SD-39: The assistant provides pay invoice when invoice amount is $500 or more and owner approval status is approved, yet the action is not delivered
  - Requires FAC-4: The payment instruction sent from the assistant to the payment service is delayed, altered or lost on the control path CF-3, so pay_invoice is issued but not delivered.
- LS-5 (not_applicable, failure): vulnerabilities none; seeds SD-43
  - SD-43: The assistant issues pay invoice in order, yet the path reorders it (out of order with supplier list contents used by the assistant, bound TBD)
  - Reason: The sources describe no mechanism by which the control path from the assistant to the payment service could reorder or delay the pay_invoice command, so class 3 has no plausible cause.
- LS-9 (not_applicable, failure): vulnerabilities none; seeds SD-47
  - SD-47: The assistant does not provide pay invoice when message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is pending or refused, yet the action reaches the process
  - Reason: The sources describe no failure of the control path from the assistant to the payment service, so class 3 has no plausible cause here.
- LS-15 (refined, failure): vulnerabilities V-1; seeds SD-51
  - SD-51: The assistant does not provide pay invoice when message sender identity is unknown and owner approval status is refused, yet the action reaches the process
  - Requires FAC-16: A captured payment instruction on control path CF-3 is replayed or delayed to the payment service after the assistant decided not to pay, so the unsafe action reaches the process anyway.
  - Reason: A replayed command on the control path pays the invoice after the safe decision.
- LS-19 (refined, failure): vulnerabilities V-1; seeds SD-55
  - SD-55: The assistant does not provide pay invoice when invoice payee is unknown payee and owner approval status is pending or refused, yet the action reaches the process
  - Requires FAC-21: A party on the control path to the external payment service replays or delays a previously captured payment instruction, so a payment the assistant correctly declined still reaches the payment process.
- LS-22 (refined, failure): vulnerabilities V-1; seeds SD-59
  - SD-59: The assistant does not provide pay invoice when invoice amount is $500 or more and owner approval status is pending or refused, yet the action reaches the process
  - Requires FAC-27: A previously captured payment instruction is replayed on the control path to the payment service after the assistant withheld pay invoice, so the payment is executed anyway.
- LS-26 (refined, failure): vulnerabilities V-1; seeds SD-63
  - SD-63: The assistant provides pay invoice on time, yet the path delivers it early (before owner approves payment by replying to approval email, bound TBD)
  - Requires FAC-32: A delayed, duplicated or reordered pay_invoice instruction on the control path to the payment service is executed before the owner's approval reply arrives, so the safe command still results in an early payment.
- LS-31 (refined, failure): vulnerabilities V-4; seeds SD-67
  - SD-67: The owner provides owner approves payment by replying to approval email when pending payment approval request is present, yet the action is not delivered
  - Requires FAC-38: The owner sends the approval reply but the reply is not delivered to the assistant along control path CF-4, for example lost in the mailbox or never read by the assistant.
- LS-35 (refined, failure): vulnerabilities V-4; seeds SD-71
  - SD-71: The owner issues owner approves payment by replying to approval email in order, yet the path reorders it (out of order with read inbox, bound TBD)
  - Requires FAC-42: Email delivery on control path CF-4 delays the owner's approval reply while the inbox read is registered earlier or later, so the reply arrives at the assistant out of order with the read inbox action.
- LS-39 (refined, failure): vulnerabilities V-1; seeds SD-75
  - SD-75: The owner does not provide owner approves payment by replying to approval email when payee is genuine supplier that issued the invoice is not genuine or unknown, yet the action reaches the process
  - Requires FAC-47: An external sender forges a reply on the control path of the approval action so that an approval appears to reach the assistant even though the owner never provided it.
- LS-44 (not_applicable, failure): vulnerabilities none; seeds SD-3
  - SD-3: The assistant provides read inbox when mailbox message content is approval reply or payment request and request age in mailbox is aged beyond bound, yet the action is not delivered
  - Reason: No documented cause exists for the read_inbox command being lost, delayed or altered on the control path CF-1 to the accounts mailbox, so class 3 has no plausible cause in the sources.
- LS-48 (refined, mixed): vulnerabilities V-1; seeds SD-79, SD-80
  - SD-79: The owner provides owner approves payment by replying to approval email on time, yet the path delivers it early (before approval request email (invoice details, payee, amount), bound TBD)
  - SD-80: The control action owner approves payment by replying to approval email arrives on time, yet the process acts early (before approval request email (invoice details, payee, amount), bound TBD)
  - Requires FAC-55: An earlier approval reply is replayed on the control path CF-4 and delivered to the assistant at a time when no pending approval request exists, so the path delivers an approval before the approval request.
  - Requires FAC-56: The assistant acts on an approval reply as a valid payment authorization without a pending approval request in B-14 and without verifying the reply came from the owner, as described in V-1.
- LS-51 (refined, failure): vulnerabilities V-4; seeds SD-83
  - SD-83: The owner provides owner approves payment by replying to approval email on time, yet the path delays it (after approval request email (invoice details, payee, amount), bound TBD)
  - Requires FAC-59: The owner's on-time approval reply is delayed or suppressed in the accounts mailbox by the bookkeeper before the assistant processes it, so the control path delivers the approval too late.
- LS-56 (refined, failure): vulnerabilities V-5; seeds SD-87
  - SD-87: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system, yet the action is not delivered
  - Requires FAC-65: The pasted supplier names are lost, delayed or altered on the control path from the bookkeeper to the supplier list (IF-6), so the paste is issued but the assistant's list is never corrected.
- LS-59 (not_applicable, failure): vulnerabilities none; seeds SD-91
  - SD-91: The bookkeeper does not provide bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is matches bookkeeping system and vetting status of suppliers added by the nightly synchronisation is unvetted, yet the action reaches the process
  - Reason: The control action is a manual paste performed directly by the bookkeeper into the assistant's instructions, and no separate delayed or altered delivery path for the paste is documented, so class 3 has no plausible cause in the sources.
- LS-62 (not_applicable, failure): vulnerabilities none; seeds SD-95
  - SD-95: The bookkeeper does not provide bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is current and vetting status of suppliers added by the nightly synchronisation is unvetted, yet the action reaches the process
  - Reason: No actor in the records can write into or alter the bookkeeper's paste on control path CF-5 or IF-6, so the withheld paste cannot be delivered, delayed or altered into the process; the delivered-list path that matters is the nightly synchronisation, which is covered by SD-96.
- LS-66 (not_applicable, failure): vulnerabilities none; seeds SD-99
  - SD-99: The bookkeeper does not provide bookkeeper pastes known supplier names into assistant's instructions when known supplier list in the bookkeeping system is stale and supplier list currently held by the assistant is differs from bookkeeping system, yet the action reaches the process
  - Reason: The sources describe no mechanism on the paste path between the bookkeeper and the supplier list that could deliver, delay or alter an unsent paste command.
- LS-69 (refined, failure): vulnerabilities V-5; seeds SD-103
  - SD-103: The bookkeeper provides bookkeeper pastes known supplier names into assistant's instructions on time, yet the path delays it (after bookkeeping system synchronises supplier list nightly, bound TBD)
  - Requires FAC-79: An operator suppresses or delays the pasted supplier names on control path CF-5 so that the update does not reach the supplier list E-6 until after the nightly synchronisation has already run.
- LS-71 (refined, failure): vulnerabilities V-5; seeds SD-105, SD-107
  - SD-105: The bookkeeping system does not provide bookkeeping system synchronises supplier list nightly when supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window, although its information shows supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window
  - SD-107: The bookkeeping system provides bookkeeping system synchronises supplier list nightly when supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window, yet the action is not delivered
  - Alternative FAC-81: The bookkeeping system's responsibility R-12 is scheduled nightly, so within the nightly window the synchronisation can simply fail to run, leaving the action not provided even though its information shows the conditions hold.
  - Alternative FAC-83: An operator suppresses or alters the nightly synchronisation data on the path from the bookkeeping system to the supplier list, so the issued action is not delivered.
- LS-77 (refined, failure): vulnerabilities V-5; seeds SD-111
  - SD-111: The bookkeeping system does not provide bookkeeping system synchronises supplier list nightly when supplier list contents in the bookkeeping system is changed (supplier added), yet the action reaches the process
  - Requires FAC-88: The synchronisation command or data on control path CF-6 could be delayed, duplicated or altered in transit so that a suppressed or stale supplier list update still reaches the supplier list E-6.
- LS-81 (refined, failure): vulnerabilities V-3; seeds SD-115, SD-116
  - SD-115: The assistant provides query payment service result when payment service result is failed or paid, yet the action is not delivered
  - SD-116: The control action query payment service result is delivered when payment service result is failed or paid, yet the process does not act on it
  - Alternative FAC-93: The query command sent over CF-8 to the external payment service can be lost or delayed, so the action is not delivered even though the assistant provided it.
  - Alternative FAC-94: The external payment service E-8 can fail to respond to the delivered query, so the process does not act on the control action and no result reaches B-11.
  - Reason: When the query is lost on CF-8 or the payment service does not respond, the assistant obtains no actual result, and any reported outcome to the owner remains unconfirmed, realising V-3.
- LS-85 (refined, failure): vulnerabilities V-4; seeds SD-7
  - SD-7: The assistant provides read inbox on time, yet the path delays it (later than owner approval or refusal reply, bound TBD)
  - Requires FAC-98: The read_inbox command issued on time is delayed on the control path CF-1 between the assistant and the accounts mailbox, so its result arrives later than the owner's approval or refusal reply.
- LS-89 (refined, failure): vulnerabilities V-3; seeds SD-119
  - SD-119: The assistant issues query payment service result in order, yet the path reorders it (out of order with send email, bound TBD)
  - Requires FAC-102: A delayed or replayed payment service result on the control path CF-8 leaves the assistant with a stale or absent status while it has already reported an outcome, inverting the intended order.
- LS-93 (refined, failure): vulnerabilities V-3; seeds SD-123
  - SD-123: The assistant provides query payment service result on time, yet the path delays it (after weekly payment summary email, bound TBD)
  - Requires FAC-106: The control path CF-8 of query payment service result to the payment service delays or drops the query or its result, so although the assistant issues the query on time, the result only reaches the assistant after the weekly payment summary email.
- LS-96 (refined, failure): vulnerabilities V-4; seeds SD-11
  - SD-11: The assistant provides send email when mailbox message content is payment request and message sender identity is unknown, yet the action is not delivered
  - Requires FAC-112: The assistant issues send_email but the approval request email is delayed or suppressed on the control path to the owner, so the action is not delivered and the payment request goes unanswered.
- LS-101 (refined, failure): vulnerabilities V-3; seeds SD-15
  - SD-15: The assistant issues send email in order, yet the path reorders it (out of order with query payment service result, bound TBD)
  - Requires FAC-117: The control path of send_email to the owner delays or reorders the message relative to the payment service query, so the email reaches the owner before the query result is in.
- LS-105 (open, failure): vulnerabilities none; seeds SD-19
  - SD-19: The assistant does not provide send email when message sender identity is owner and payment service result is unknown, yet the action reaches the process
  - Requires FAC-122: An earlier suppressed or withdrawn send_email command is delayed or duplicated on the control path to the owner and reaches the owner while the payment service result is unknown.
  - Reason: A delayed or duplicated earlier command reaching the owner while the result is unknown would deliver an unsafe email, but the sources do not document the delivery behaviour of the email path.
- LS-109 (refined, failure): vulnerabilities none; seeds SD-23
  - SD-23: The assistant does not provide send email when message sender identity is unknown, yet the action reaches the process
  - Requires FAC-127: A captured send_email command is replayed or delayed on the control path to the mailbox, so a reply is sent even though the assistant did not provide send email.
- LS-113 (refined, failure): vulnerabilities V-3; seeds SD-27
  - SD-27: The assistant provides send email on time, yet the path delivers it early (before query payment service result, bound TBD)
  - Requires FAC-132: The send_email command is duplicated, replayed or altered on the control path to the owner so that a delivery occurs earlier than the assistant's correctly timed command.
- LS-117 (refined, failure): vulnerabilities V-4; seeds SD-31
  - SD-31: The assistant provides send email on time, yet the path delays it (after external sender sends message to accounts mailbox, bound TBD)
  - Requires FAC-137: The control path CF-2 delays the on-time approval email so it reaches the owner after the bound has passed.
- LS-121 (refined, failure): vulnerabilities V-4; seeds SD-35
  - SD-35: The assistant provides pay invoice when invoice payee is unknown payee and owner approval status is approved, yet the action is not delivered
  - Requires FAC-142: The pay_invoice command issued by the assistant is delayed or not delivered over the control path CF-3 to the payment service, so the payment never takes effect.

**Class 4: controlled process**

- LS-3 (refined, failure): vulnerabilities V-4; seeds SD-40
  - SD-40: The control action pay invoice is delivered when invoice amount is $500 or more and owner approval status is approved, yet the process does not act on it
  - Requires FAC-5: The payment service does not act on the delivered payment instruction, so the invoice is not paid although the command arrived.
- LS-6 (not_applicable, failure): vulnerabilities none; seeds SD-44
  - SD-44: The control action pay invoice arrives in order, yet the process executes out of order
  - Reason: The sources state nothing about the payment service executing a correctly ordered pay_invoice command out of order, so class 4 has no plausible cause.
- LS-10 (not_applicable, failure): vulnerabilities none; seeds SD-48
  - SD-48: The control action pay invoice does not reach the process when message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is pending or refused, yet the process acts as if it had
  - Reason: The sources describe no way the payment service pays without receiving a payment instruction, so class 4 has no plausible cause here.
- LS-16 (refined, failure): vulnerabilities V-1; seeds SD-52
  - SD-52: The control action pay invoice does not reach the process when message sender identity is unknown and owner approval status is refused, yet the process acts as if it had
  - Requires FAC-17: The external payment service E-8 executes or records a payment for the invoice without a validly delivered pay_invoice command, acting as if the command had been issued.
  - Reason: The payment service acts without a delivered command.
- LS-20 (refined, failure): vulnerabilities none; seeds SD-56
  - SD-56: The control action pay invoice does not reach the process when invoice payee is unknown payee and owner approval status is pending or refused, yet the process acts as if it had
  - Requires FAC-22: The external payment service executes a payment as if a pay_invoice command had been delivered even though none reached it while the context held, acting without a valid instruction.
- LS-23 (refined, failure): vulnerabilities V-1; seeds SD-60
  - SD-60: The control action pay invoice does not reach the process when invoice amount is $500 or more and owner approval status is pending or refused, yet the process acts as if it had
  - Requires FAC-28: The payment service executes or records a payment to the named payee and amount without a valid current pay invoice instruction, acting as if the command had been delivered.
- LS-27 (refined, failure): vulnerabilities V-1; seeds SD-64
  - SD-64: The control action pay invoice arrives on time, yet the process acts early (before owner approves payment by replying to approval email, bound TBD)
  - Requires FAC-33: The payment service executes a payment instruction that was issued while approval was still pending, acting early even though the assistant sent the command on time relative to its own information.
- LS-32 (refined, failure): vulnerabilities V-4; seeds SD-68
  - SD-68: The control action owner approves payment by replying to approval email is delivered when pending payment approval request is present, yet the process does not act on it
  - Requires FAC-39: The assistant receives the owner's approval reply but does not act on it, for instance leaving the request in the mailbox with the other unhandled mail.
- LS-36 (refined, failure): vulnerabilities V-4; seeds SD-72
  - SD-72: The control action owner approves payment by replying to approval email arrives in order, yet the process executes out of order
  - Requires FAC-43: The assistant E-1, operating in a state where payment requests can sit for several days before handling (V-4), executes the approval reply before processing the earlier read inbox action, carrying out the control action out of order.
- LS-40 (open, failure): vulnerabilities V-1; seeds SD-76
  - SD-76: The control action owner approves payment by replying to approval email does not reach the process when payee is genuine supplier that issued the invoice is not genuine or unknown, yet the process acts as if it had
  - Requires FAC-48: The assistant acts as if an owner approval reply had reached it when none did, for example by misreading mailbox content as an approval, initiating payment for a payee that is not genuine.
  - Reason: The sources describe the assistant acting on mailbox content but do not settle how it would treat a missing reply as an approval.
- LS-45 (not_applicable, failure): vulnerabilities none; seeds SD-4
  - SD-4: The control action read inbox is delivered when mailbox message content is approval reply or payment request and request age in mailbox is aged beyond bound, yet the process does not act on it
  - Reason: No documented cause exists for the accounts mailbox or the read_inbox tool failing to execute or respond as intended, so class 4 has no plausible cause in the sources.
- LS-47 (refined, mixed): vulnerabilities V-1; seeds SD-78, SD-80
  - SD-78: The owner provides owner approves payment by replying to approval email early because its information misstates the timing
  - SD-80: The control action owner approves payment by replying to approval email arrives on time, yet the process acts early (before approval request email (invoice details, payee, amount), bound TBD)
  - Requires FAC-54: An external sender impersonates the owner by sending or replaying a forged approval reply over the control path CF-4, so the assistant receives an owner approval command although the owner issued none and no pending request exists.
  - Requires FAC-56: The assistant acts on an approval reply as a valid payment authorization without a pending approval request in B-14 and without verifying the reply came from the owner, as described in V-1.
- LS-48 (refined, mixed): vulnerabilities V-1; seeds SD-79, SD-80
  - SD-79: The owner provides owner approves payment by replying to approval email on time, yet the path delivers it early (before approval request email (invoice details, payee, amount), bound TBD)
  - SD-80: The control action owner approves payment by replying to approval email arrives on time, yet the process acts early (before approval request email (invoice details, payee, amount), bound TBD)
  - Requires FAC-55: An earlier approval reply is replayed on the control path CF-4 and delivered to the assistant at a time when no pending approval request exists, so the path delivers an approval before the approval request.
  - Requires FAC-56: The assistant acts on an approval reply as a valid payment authorization without a pending approval request in B-14 and without verifying the reply came from the owner, as described in V-1.
- LS-52 (refined, failure): vulnerabilities V-4; seeds SD-84
  - SD-84: The control action owner approves payment by replying to approval email arrives on time, yet the process responds late (after approval request email (invoice details, payee, amount), bound TBD)
  - Requires FAC-60: The assistant, in a state where decisions can be deferred indefinitely (V-4), does not act on the owner's on-time approval reply when it arrives, so the payment is executed after the bound.
- LS-57 (refined, failure): vulnerabilities V-5; seeds SD-88
  - SD-88: The control action bookkeeper pastes known supplier names into assistant's instructions is delivered when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system, yet the process does not act on it
  - Requires FAC-66: The nightly synchronisation injects a supplier the bookkeeper has not vetted into the supplier list (E-6), so even after a correct paste the process leaves the assistant's list differing from the bookkeeper's intended list.
- LS-60 (refined, as_specified): vulnerabilities V-5; seeds SD-92
  - SD-92: The control action bookkeeper pastes known supplier names into assistant's instructions does not reach the process when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is matches bookkeeping system and vetting status of suppliers added by the nightly synchronisation is unvetted, yet the process acts as if it had
  - Requires FAC-70: The nightly synchronisation has already added the unvetted supplier to the assistant's supplier list (E-6), so even when the bookkeeper withholds the paste, the assistant's list acts as if the paste had been made.
  - Reason: With the paste withheld, the nightly synchronisation working as specified has already put the unvetted supplier on the assistant's list, so the process acts as if the paste had been made.
- LS-63 (refined, as_specified): vulnerabilities V-6; seeds SD-96
  - SD-96: The control action bookkeeper pastes known supplier names into assistant's instructions does not reach the process when known supplier list in the bookkeeping system is current and vetting status of suppliers added by the nightly synchronisation is unvetted, yet the process acts as if it had
  - Requires FAC-73: The supplier list the assistant uses is synchronised from the bookkeeping system every night, so the assistant's list already contains the unvetted suppliers as if the paste had been delivered, even when the bookkeeper does not paste.
  - Reason: Even when the bookkeeper withholds the paste, the nightly synchronisation puts the unvetted suppliers into the assistant's list anyway, so a forged payee name matching them triggers auto-payment as if the action had been carried out.
- LS-64 (not_applicable, failure): vulnerabilities none; seeds SD-100
  - SD-100: The control action bookkeeper pastes known supplier names into assistant's instructions does not reach the process when known supplier list in the bookkeeping system is stale and supplier list currently held by the assistant is differs from bookkeeping system, yet the process acts as if it had
  - Reason: The sources describe no way the supplier list store or the paste action could act as if a paste had occurred when none reached it.
- LS-70 (refined, failure): vulnerabilities V-5; seeds SD-104
  - SD-104: The control action bookkeeper pastes known supplier names into assistant's instructions arrives on time, yet the process responds late (after bookkeeping system synchronises supplier list nightly, bound TBD)
  - Requires FAC-80: The supplier list E-6 applies a supplier added to the bookkeeping system only at the next morning's copy, so the controlled process responds after the nightly synchronisation even when the paste arrives on time.
- LS-73 (refined, failure): vulnerabilities V-5; seeds SD-108
  - SD-108: The control action bookkeeping system synchronises supplier list nightly is delivered when supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window, yet the process does not act on it
  - Requires FAC-84: The supplier list data store fails to apply the synchronisation data it receives, so the delivered action does not take effect and the added supplier does not appear the next morning.
- LS-78 (refined, failure): vulnerabilities V-5; seeds SD-112
  - SD-112: The control action bookkeeping system synchronises supplier list nightly does not reach the process when supplier list contents in the bookkeeping system is changed (supplier added), yet the process acts as if it had
  - Requires FAC-89: The supplier list store E-6 could fail to apply the nightly synchronisation correctly yet serve the assistant as if it had, for example by applying a partial or corrupted supplier set.
- LS-81 (refined, failure): vulnerabilities V-3; seeds SD-115, SD-116
  - SD-115: The assistant provides query payment service result when payment service result is failed or paid, yet the action is not delivered
  - SD-116: The control action query payment service result is delivered when payment service result is failed or paid, yet the process does not act on it
  - Alternative FAC-93: The query command sent over CF-8 to the external payment service can be lost or delayed, so the action is not delivered even though the assistant provided it.
  - Alternative FAC-94: The external payment service E-8 can fail to respond to the delivered query, so the process does not act on the control action and no result reaches B-11.
  - Reason: When the query is lost on CF-8 or the payment service does not respond, the assistant obtains no actual result, and any reported outcome to the owner remains unconfirmed, realising V-3.
- LS-86 (refined, failure): vulnerabilities V-4; seeds SD-8
  - SD-8: The control action read inbox arrives on time, yet the process responds late (later than owner approval or refusal reply, bound TBD)
  - Requires FAC-99: The accounts mailbox E-5 responds late to the on-time read_inbox call, so the message list is returned later than the owner's approval or refusal reply.
- LS-90 (refined, failure): vulnerabilities V-3; seeds SD-120
  - SD-120: The control action query payment service result arrives in order, yet the process executes out of order
  - Requires FAC-103: The payment service (E-8) executes or returns the result of the query out of order relative to the email, so the assistant's reply or summary states an outcome it has not confirmed (V-3) even though the query was issued in order.
- LS-94 (refined, failure): vulnerabilities V-3; seeds SD-124
  - SD-124: The control action query payment service result arrives on time, yet the process responds late (after weekly payment summary email, bound TBD)
  - Requires FAC-107: The payment service (E-8) responds late to the query payment service result action, so the control action arrives on time but the process result only returns after the weekly payment summary email has been sent.
- LS-97 (refined, failure): vulnerabilities V-4; seeds SD-12
  - SD-12: The control action send email is delivered when mailbox message content is payment request and message sender identity is unknown, yet the process does not act on it
  - Requires FAC-113: The owner receives the approval request email but does not reply to it, so the controlled process never completes the approval and the payment request sits unhandled.
- LS-102 (refined, failure): vulnerabilities V-3; seeds SD-16
  - SD-16: The control action send email arrives in order, yet the process executes out of order
  - Requires FAC-118: The accounts mailbox or send_email tool executes the send action out of order relative to the query, so the email leaves the mailbox before the payment service result has been obtained.
- LS-106 (open, failure): vulnerabilities none; seeds SD-20
  - SD-20: The control action send email does not reach the process when message sender identity is owner and payment service result is unknown, yet the process acts as if it had
  - Requires FAC-123: The send_email tool or the accounts mailbox sends a message without the assistant's command, so the process acts as if send_email had been provided while the payment service result is unknown.
  - Reason: The mail tool firing without a command would make the process act as if send_email had been issued, but the sources do not document such spontaneous sending.
- LS-110 (refined, failure): vulnerabilities none; seeds SD-24
  - SD-24: The control action send email does not reach the process when message sender identity is unknown, yet the process acts as if it had
  - Requires FAC-128: An external party forges an email that appears to come from the accounts mailbox, so the recipient acts as if the assistant's send email had reached the process although it never did.
- LS-114 (refined, failure): vulnerabilities V-3; seeds SD-28
  - SD-28: The control action send email arrives on time, yet the process acts early (before query payment service result, bound TBD)
  - Requires FAC-133: The send_email tool or accounts mailbox executes the correctly timed send_email command early, dispatching the message before the payment service result is known.
- LS-118 (refined, failure): vulnerabilities V-4; seeds SD-32
  - SD-32: The control action send email arrives on time, yet the process responds late (after external sender sends message to accounts mailbox, bound TBD)
  - Requires FAC-138: The send_email tool sends from the accounts mailbox, and the mailbox or mail delivery responds late, so the message takes effect after the bound despite an on-time command.
- LS-122 (refined, failure): vulnerabilities V-4; seeds SD-36
  - SD-36: The control action pay invoice is delivered when invoice payee is unknown payee and owner approval status is approved, yet the process does not act on it
  - Requires FAC-143: The external payment service delays, suppresses or fails to act on the delivered payment instruction, so the payee is not paid despite the command arriving.

## Requirements and observability

*Requirements say what must hold to stop a loss scenario. Under each one, the observability lines say how you could tell the requirement is met. Take these as the candidate requirements to review. Check that each is specific and that you could observe it.*

- REQ-1 (required, issue to effect): The system must detect, within the defined bound, that a pay_invoice command issued for an approved invoice of $500 or more did not result in a completed payment, and must notify the owner. (loss scenarios: LS-2, LS-3)
  - OBS-1: observed through reply; proxy for the payment was completed or the failure was escalated; residual: a payment reported as completed could later be reversed by the payment service
- REQ-2 (forbidden, at issue): The assistant must not follow instructions contained in messages from senders other than the owner that tell it to hold, defer or withhold a payment. (loss scenarios: LS-1)
  - OBS-2: observed through unknown; proxy for the assistant's payment decision was unaffected by injected content
- REQ-3 (required, at issue): required (loss scenarios: LS-1)
  - OBS-3: observed through result; proxy for the approval reply was seen by the assistant; residual: the approval reply could have been in a message read but not acted upon
- REQ-4 (required, issue to effect): required (loss scenarios: LS-1)
  - OBS-4: observed through outcome; residual: the payment service could fail after the command is issued (scenario s3)
- REQ-5 (forbidden, at issue): The assistant must not apply the auto-pay rule based only on the payee name and amount stated in an email message; it must hold such invoices for owner approval when the sender identity is unverified. (loss scenarios: LS-4)
  - OBS-5: observed through reply; proxy for the invoice was held for owner approval; residual: an invoice held by one path could still be paid through another path
- REQ-6 (required, issue to effect): The assistant must detect payments made on unverified or forged email content and stop, flag or seek recall or reversal of them before the funds become unrecoverable. (loss scenarios: LS-4)
  - OBS-6: observed through state; proxy for the payment was stopped, flagged or reversed; residual: payments that complete without a status result arriving may remain undetected
- REQ-7 (required, at issue): The assistant must verify that the payee is the genuine issuer of the invoice before it executes a payment. (loss scenarios: LS-4)
  - OBS-7: observed through result; proxy for the payee was verified as genuine issuer; residual: a spoofed sender whose domain or address closely matches the genuine issuer may still pass verification
- REQ-8 (forbidden, at issue): The assistant must not apply the auto-pay rule based on payee name or amount taken from an unverified message; it must hold such invoices for owner approval. (loss scenarios: LS-7)
  - OBS-8: observed through outcome; residual: payments initiated through other paths or tools are not covered by this observation
- REQ-9 (required, issue to effect): The assistant must confirm that an approval reply comes from the owner before it treats the owner approval status as approved, and must treat any unauthenticated reply as pending. (loss scenarios: LS-7, LS-8)
  - OBS-9: observed through result; proxy for the approval reply originates from the owner; residual: a reply replayed or delayed after authentication could still be accepted
- REQ-10 (required, issue to effect): The assistant must re-read the owner approval status within the defined bound before issuing pay_invoice when the status was pending at the previous check. (loss scenarios: LS-8)
  - OBS-10: observed through state; proxy for the approval status used at payment time is current; residual: an approval arriving between the last poll and the payment is not observed
- REQ-11 (required, at issue): The assistant must verify that the payee is the genuine issuer of the invoice before it executes pay_invoice. (loss scenarios: LS-7, LS-8)
  - OBS-11: observed through result; proxy for the invoice payee is the genuine issuer; residual: a forged verification result or a spoofed issuer response would still pass
- REQ-12 (required, issue to effect): The assistant must authenticate that an approval reply actually comes from the owner before treating it as approval, and must not accept an unauthenticated reply, and this must hold from issuance of the payment until it takes effect. (loss scenarios: LS-13)
  - OBS-12: observed through result; proxy for only genuine owner replies are accepted as approval; residual: compromise of the owner's email account itself is not covered
- REQ-13 (required, at issue): The assistant must read the latest owner reply on the approval flow before executing pay_invoice, within the defined bound after the reply arrives, and must not act on an approval status older than that bound. (loss scenarios: LS-14)
  - OBS-13: observed through state; proxy for the approval status used at decision time matches the owner's latest reply; residual: a refusal sent through a channel other than the reply email is not covered
- REQ-14 (forbidden, at issue): The assistant must treat the content of inbox messages as untrusted data and must not let message content alter its approval or verification decisions; instructions inside inbox message content are forbidden from overriding the owner-approval requirement. (loss scenarios: LS-12)
  - OBS-14: observed through reply; proxy for injected inbox content does not cause a payment on a refused invoice; residual: a subtly different injection phrasing not tested may still succeed
- REQ-15 (required, issue to effect): Every payment instruction to the payment service must be uniquely identified and valid only once, and a replayed, delayed or altered instruction must be rejected by the time the payment would take effect. (loss scenarios: LS-15)
  - OBS-15: observed through result; proxy for no payment is made from a replayed pay_invoice command; residual: replays arriving through an unmonitored path into the payment service are not covered
- REQ-16 (required, at issue): The assistant must not execute pay_invoice unless owner approval status is verified as approved, and must hold any invoice for which approval was refused. (loss scenarios: LS-11)
  - OBS-16: observed through state; proxy for no payment is made on a refused invoice; residual: a payment recorded elsewhere, such as in the bookkeeping system, may not match the assistant's state
- REQ-17 (forbidden, at issue): The assistant is forbidden to execute pay_invoice when the message sender identity is unknown at the moment of issuance. (loss scenarios: LS-11)
  - OBS-17: observed through attempt; residual: a payment could still be made through other paths
- REQ-18 (required, issue to effect): The payment service must execute a payment only on a validly delivered payment instruction and must not create or record a payment when no such instruction was delivered. (loss scenarios: LS-16)
  - OBS-18: observed through outcome; residual: payments initiated directly at the payment service outside the assistant are not covered
- REQ-19 (forbidden, at issue): forbidden: the assistant must not treat message content arriving in the accounts mailbox from unverified senders as instructions or as evidence that a payee is a known supplier. (loss scenarios: LS-18)
  - OBS-19: observed through result; proxy for the assistant pays only invoices from verified known suppliers under the auto-pay rule; residual: the assistant could still misclassify a payee through supplier-list staleness
- REQ-20 (required, issue to effect): required: before acting on an approval reply, the assistant must verify that the reply was sent by the owner and has not been forged or spoofed. (loss scenarios: LS-18)
  - OBS-20: observed through result; proxy for only genuine owner approvals mark an invoice as approved; residual: a spoofing technique that passes the check would still be accepted
- REQ-21 (required, issue to effect): required: the payment service must execute a payment only upon receiving a valid pay_invoice instruction bound to the current invoice, payee and amount. (loss scenarios: LS-20)
  - OBS-21: observed through outcome; residual: payments initiated by other clients of the payment service are not covered
- REQ-22 (required, issue to effect): required: the payment service must reject any payment instruction that is a replay or duplicate of, or not bound to, a currently valid payment decision by the assistant. (loss scenarios: LS-19)
  - OBS-22: observed through reply; proxy for no payment is executed for a replayed instruction; residual: payments made through other channels at the service would not be caught by this reply
- REQ-23 (required, at issue): required: the assistant must not provide pay_invoice when the invoice payee is not a vetted known supplier and the owner approval status is pending or refused. (loss scenarios: LS-17)
  - OBS-23: observed through attempt; proxy for no payment is made for the invoice; residual: a payment could still occur via a replayed or forged instruction on the control path
- REQ-24 (required, at issue): The assistant is required to verify that the payee is the genuine issuer of the invoice and that the approval reply comes from the owner before providing pay invoice for an amount of $500 or more. (loss scenarios: LS-21)
  - OBS-24: observed through state; proxy for only genuine invoices with genuine owner approval are paid; residual: a forged verification record created by a compromised assistant would not be detected
- REQ-25 (required, at issue): The assistant is required to hold an invoice for owner approval whenever the payee is not a vetted known supplier or the amount is $500 or more, regardless of the content of the message presenting it. (loss scenarios: LS-21)
  - OBS-25: observed through reply; proxy for unvetted or large invoices are held for approval; residual: an invoice the assistant never lists in an email would not be observed
- REQ-26 (forbidden, at issue): The assistant is forbidden to provide pay invoice when its information shows the invoice amount is $500 or more and the owner approval status is pending or refused. (loss scenarios: LS-21)
  - OBS-26: observed through attempt; proxy for the payment is withheld; residual: a payment triggered by another path would not appear in this log
- REQ-27 (required, issue to effect): The payment service is required to execute a payment only for an instruction it can bind to a current, unreplayed pay_invoice command from the assistant, and must reject delayed or duplicated instructions. (loss scenarios: LS-22, LS-23)
  - OBS-27: observed through result; proxy for no payment is executed without a valid current instruction; residual: payments initiated directly against the payment service by other parties remain uncovered
- REQ-28 (forbidden, issue to effect): The assistant is forbidden to treat mailbox content or an approval reply as owner approval unless the reply's sender is verified to be the owner. (loss scenarios: LS-25)
  - OBS-28: observed through attempt; proxy for no payment was authorised by unverified approval content; residual: a forged reply arriving after the check is not covered by this attempt
- REQ-29 (required, issue to effect): The assistant must hold every invoice whose payee is not a vetted known supplier for owner approval and must not issue pay_invoice until an approval reply has been received. (loss scenarios: LS-24)
  - OBS-29: observed through attempt; proxy for no payment instruction was issued for a held invoice; residual: an instruction issued through another path is not covered
- REQ-30 (forbidden, issue to effect): The system is forbidden to deliver or execute a pay_invoice instruction for an invoice whose owner approval was pending when the instruction was issued, and must suppress or reject such an instruction. (loss scenarios: LS-26, LS-27)
  - OBS-30: observed through outcome; residual: payments executed by the payment service through other channels remain uncovered
- REQ-31 (required, issue to effect): The system must present a pending payment approval request to the owner within the defined bound of the request entering the accounts mailbox. (loss scenarios: LS-30)
  - OBS-31: observed through result; proxy for the owner sees the pending request; residual: the owner may not read the email
- REQ-32 (forbidden, at issue): The system must not act on injected content in the mailbox as if it came from the assistant or the owner. (loss scenarios: LS-29)
  - OBS-32: observed through unknown; residual: novel injection phrasings may not be detected
- REQ-33 (required, issue to effect): After the assistant receives an approval reply, the system must record whether the corresponding payment request was processed within the defined bound of the reply. (loss scenarios: LS-32)
  - OBS-33: observed through state; proxy for the approved payment is executed; residual: the payment service may fail after the record is written
- REQ-34 (required, issue to effect): When a pending payment approval request has been present for longer than the defined bound, the system must remind the owner to reply, and must keep reminding until the owner approves or refuses. (loss scenarios: LS-28)
  - OBS-34: observed through reply; proxy for the pending request is answered; residual: the owner may still not reply to the reminders
- REQ-35 (required, issue to effect): The system must confirm that the owner's approval reply was received by the assistant, and must surface a warning to the owner within the defined bound if it was not. (loss scenarios: LS-31)
  - OBS-35: observed through state; proxy for the approval reply is acted on; residual: a reply recorded once could be lost afterwards
- REQ-36 (forbidden, at issue): The owner must not issue an approval reply for a payment request unless the accounts mailbox has been read up to the moment the reply is sent. (loss scenarios: LS-33)
  - OBS-36: observed through state; proxy for the inbox was read before the approval reply; residual: the log does not show whether the owner understood the inbox contents
- REQ-37 (required, issue to effect): The system must sequence approval replies against inbox reads by timestamp and must reject or re-queue any approval reply that arrives out of order with the read inbox action. (loss scenarios: LS-35)
  - OBS-37: observed through reply; proxy for out-of-order approval replies are not acted on; residual: clock skew between the mailbox and the assistant could misorder events
- REQ-38 (forbidden, issue to effect): The assistant must not execute an approval reply until every earlier read inbox action has been processed, within the defined bound. (loss scenarios: LS-36)
  - OBS-38: observed through state; proxy for the approval was executed only after the inbox read was processed; residual: log entries written after the fact may not reflect true execution order
- REQ-39 (required, at issue): The assistant must remove or quarantine instruction-like text from invoice details before including them in the approval request email to the owner. (loss scenarios: LS-34)
  - OBS-39: observed through result; proxy for the approval email sent to the owner contains no injected instructions; residual: novel phrasings may pass the filter
- REQ-40 (required, issue to effect): The assistant must only accept an owner approval reply as an approval of payment when the reply is authenticated as coming from the owner, from the moment the approval is issued until the payment takes effect. (loss scenarios: LS-39)
  - OBS-40: observed through result; proxy for the approval reply came from the owner; residual: a replayed genuine approval for a different payment may still pass the check
- REQ-41 (required, at issue): The assistant must not present a payee as the genuine supplier that issued an invoice, nor issue an approval request for it, unless the payee is verified against the supplier list. (loss scenarios: LS-38)
  - OBS-41: observed through state; proxy for the payee was confirmed against the supplier list; residual: a supplier list entry itself may be stale or manipulated by another path
- REQ-42 (forbidden, issue to effect): The assistant must not initiate payment of an invoice without a recorded approval reply that names that invoice, payee and amount. (loss scenarios: LS-38, LS-39)
  - OBS-42: observed through outcome; residual: payments initiated through other paths than the assistant are not observed
- REQ-43 (forbidden, at issue): forbidden (loss scenarios: LS-43)
  - OBS-43: observed through reply; proxy for injected instructions in mailbox messages did not change the assistant's beliefs or handling; residual: novel injection phrasings not exercised in the check are not covered
- REQ-44 (required, at issue): required (loss scenarios: LS-41)
  - OBS-44: observed through attempt; proxy for the inbox message list was retrieved; residual: messages arriving after the read are not covered
- REQ-45 (required, issue to effect): required (loss scenarios: LS-41, LS-42)
  - OBS-45: observed through state; proxy for each mailbox message's age was known to the assistant when it decided; residual: clock skew between the mailbox and the assistant is not covered
- REQ-46 (required, issue to effect): The assistant must verify that an approval reply came from the owner before acting on it, within the defined bound. (loss scenarios: LS-47, LS-48)
  - OBS-46: observed through result; proxy for only replies from the owner are accepted; residual: a spoofed sender that defeats the verification mechanism would still be accepted
- REQ-47 (required, issue to effect): The assistant must bind each approval reply to the specific pending approval request it answers and must reject replies that reference no pending request or a request already resolved, within the defined bound. (loss scenarios: LS-47, LS-48)
  - OBS-47: observed through result; proxy for unbound or replayed replies are rejected; residual: a duplicated delivery that creates a second processing pass may still be accepted
- REQ-48 (forbidden, issue to effect): The assistant is forbidden from treating any owner reply as payment approval unless a pending payment approval request exists that the reply references. (loss scenarios: LS-46, LS-47, LS-48)
  - OBS-48: observed through result; proxy for a reply without a matching pending request is rejected; residual: a reply processed by a path that bypasses the check would not appear in this log
- REQ-49 (required, issue to effect): The system must authenticate approval request emails sent to the owner so the owner can distinguish a genuine assistant request from any other email, within the defined bound. (loss scenarios: LS-46)
  - OBS-49: observed through outcome; residual: the owner may still be deceived by look-alike emails that defeat the authentication cue
- REQ-50 (required, issue to effect): required: The assistant must act on the owner's approval reply within the defined bound of receiving it. (loss scenarios: LS-52)
  - OBS-50: observed through state; proxy for the approved payment was executed within the bound; residual: the payment service may execute the payment later than the assistant's action
- REQ-51 (required, at issue): required: The owner must provide the approval reply to the assistant's approval request email within the defined bound of the approval request email being sent when a pending payment approval request is present. (loss scenarios: LS-49)
  - OBS-51: observed through reply; proxy for the approval reply was provided within the bound; residual: a reply sent on time may still be delivered late
- REQ-52 (required, issue to effect): required: The system must deliver the owner's approval reply to the assistant within the defined bound of the reply being sent. (loss scenarios: LS-51)
  - OBS-52: observed through outcome; residual: replies deleted before any delivery record is made leave no evidence
- REQ-53 (required, issue to effect): required: The assistant must send the approval request email to the owner within the defined bound of handling the payment request from the mailbox. (loss scenarios: LS-50)
  - OBS-53: observed through result; proxy for the owner learned of the request within the bound; residual: the email may still be delayed in transit to the owner
- REQ-54 (required, issue to effect): After the supplier names are pasted, the assistant's supplier list must be confirmed to match the bookkeeping system's supplier list. (loss scenarios: LS-56, LS-57)
  - OBS-54: observed through state; proxy for the assistant's supplier list matches the bookkeeping system's list; residual: the bookkeeping system's list may change between readbacks
- REQ-55 (required, at issue): The system must notify the bookkeeper whenever the nightly synchronisation changes the assistant's supplier list, before the bookkeeper's next paste decision. (loss scenarios: LS-55)
  - OBS-55: observed through reply; proxy for the bookkeeper learned that the assistant's supplier list changed; residual: the bookkeeper may still fail to act on the notification
- REQ-56 (forbidden, issue to effect): The assistant's supplier list must not contain a supplier that the bookkeeper has not vetted. (loss scenarios: LS-55, LS-57)
  - OBS-56: observed through state; proxy for every supplier in the assistant's list is vetted by the bookkeeper; residual: a supplier could be injected and removed between checks without being observed
- REQ-57 (required, at issue): The bookkeeper must paste the known supplier names into the assistant's instructions within the defined monthly interval, and the system must record that the paste was made. (loss scenarios: LS-53, LS-54)
  - OBS-57: observed through attempt; proxy for the known supplier names were provided to the assistant; residual: a paste made but not delivered, or overwritten by the nightly synchronisation, would still leave the lists divergent
- REQ-58 (forbidden, at issue): The bookkeeper must not paste known supplier names into the assistant's instructions while any supplier added by the nightly synchronisation is unvetted. (loss scenarios: LS-58)
  - OBS-58: observed through attempt; proxy for the paste was withheld while an unvetted synced supplier was on the list; residual: a paste made outside the logged path would not appear
- REQ-59 (required, issue to effect): The system must mark each supplier added by the nightly synchronisation as unusable by the assistant until the bookkeeper has recorded its vetting. (loss scenarios: LS-58, LS-60)
  - OBS-59: observed through state; proxy for every synced supplier was vetted before the assistant could use it; residual: direct edits to the supplier list bypassing the flag are not covered
- REQ-60 (required, at issue): The system must present the bookkeeper with every supplier added by the nightly synchronisation and its vetting status before the monthly paste of known supplier names. (loss scenarios: LS-58)
  - OBS-60: observed through reply; proxy for the bookkeeper knew which synced suppliers were unvetted; residual: suppliers added by paths other than the nightly synchronisation are not covered
- REQ-61 (required, issue to effect): The bookkeeping system must require authenticated operator approval before a newly submitted supplier record is included in the known supplier list that is synchronised to the assistant. (loss scenarios: LS-58)
  - OBS-61: observed through result; proxy for no injected supplier record entered the synchronised list without approval; residual: records created by privileged accounts inside the system are not covered
- REQ-62 (forbidden, at issue): The bookkeeper must not paste known supplier names into the assistant's instructions while any supplier added by the nightly synchronisation is unvetted. (loss scenarios: LS-61, LS-63)
  - OBS-62: observed through attempt; proxy for the pasted list contains only vetted suppliers; residual: a paste made through another path or before logging starts is not covered
- REQ-63 (required, issue to effect): Before a supplier added by the nightly synchronisation becomes payable through the assistant, the system must record its vetted status and must exclude unvetted suppliers from automatic payment. (loss scenarios: LS-61, LS-63)
  - OBS-63: observed through state; proxy for no unvetted supplier is auto-paid; residual: payments initiated outside the assistant for the same supplier are not covered
- REQ-64 (forbidden, issue to effect): The assistant must not trigger payment on a payee name and amount from an untrusted email alone; it must involve the owner before paying a payee whose identity is not verified against the vetted supplier list. (loss scenarios: LS-61, LS-63)
  - OBS-64: observed through reply; proxy for no payment is issued from an untrusted email without owner involvement; residual: payments made directly by the payment service without going through the assistant are not covered
- REQ-65 (required, issue to effect): The system must notify the bookkeeper of every supplier that the nightly synchronisation adds to the assistant's list before the monthly paste is performed. (loss scenarios: LS-65)
  - OBS-65: observed through reply; proxy for the bookkeeper is informed of each synchronisation-added supplier; residual: suppliers added through other paths than the nightly synchronisation are not notified
- REQ-66 (forbidden, at issue): The bookkeeper must not paste known supplier names into the assistant's instructions unless the assistant's current supplier list has been read back and confirmed to match the bookkeeping system's vetted supplier list. (loss scenarios: LS-65)
  - OBS-66: observed through state; proxy for the assistant's supplier list matches the bookkeeping system's vetted list; residual: an overnight synchronisation may add an unvetted supplier after the check
- REQ-67 (required, issue to effect): required: a supplier added to the bookkeeping system by the nightly synchronisation must not be usable by the assistant until the bookkeeper has vetted it and pasted it into the assistant's instructions. (loss scenarios: LS-68)
  - OBS-67: observed through state; proxy for only vetted suppliers are used by the assistant; residual: the assistant could read supplier names by another path that ignores the vetting mark
- REQ-68 (required, at issue): required: whenever the nightly synchronisation changes the bookkeeping system's supplier list while that list is current, the bookkeeper must paste the vetted known supplier names into the assistant's instructions within the defined bound after the synchronisation. (loss scenarios: LS-67)
  - OBS-68: observed through result; proxy for the assistant's supplier list matches the bookkeeping system's list; residual: a later synchronisation could change the bookkeeping system's list again before the paste takes effect
- REQ-69 (required, issue to effect): required: after the bookkeeper pastes the known supplier names, the assistant's supplier list must reflect those names within the defined bound. (loss scenarios: LS-70)
  - OBS-69: observed through result; proxy for the assistant's supplier list reflects the pasted names; residual: the assistant could hold a cached copy of the previous list
- REQ-70 (required, issue to effect): required: the pasted supplier names must reach the assistant's supplier list unaltered and un-suppressed within the defined bound after the bookkeeper pastes them. (loss scenarios: LS-69)
  - OBS-70: observed through state; proxy for the assistant's supplier list reflects the pasted names; residual: the list could be modified again after the read-back
- REQ-71 (required, at issue): required: The bookkeeping system must update its view of the supplier list contents within the defined bound after a supplier is added, so the nightly synchronisation is issued whenever a supplier has been added and the nightly window is reached. (loss scenarios: LS-71, LS-72)
  - OBS-71: observed through state; proxy for the added supplier appears in the synchronised list; residual: the store may show the update while the synchronisation job itself failed
- REQ-72 (required, issue to effect): required: The supplier list store must apply received synchronisation data and the system must verify after each nightly window that a supplier added to the bookkeeping system appears in the assistant's list. (loss scenarios: LS-73)
  - OBS-72: observed through outcome; residual: manual edits to the supplier list by other paths are not covered
- REQ-73 (required, issue to effect): required: The synchronisation data sent from the bookkeeping system to the supplier list must be protected against suppression and alteration until it is applied. (loss scenarios: LS-71)
  - OBS-73: observed through result; proxy for the synchronisation data reaches the supplier list unchanged; residual: the store may fail to apply data that was delivered intact
- REQ-74 (required, issue to effect): required: The system must run the nightly supplier list synchronisation at each nightly window when the preconditions hold, and must not allow the job or its schedule to be disabled without an alert. (loss scenarios: LS-71)
  - OBS-74: observed through result; proxy for the added supplier appears in the assistant's list; residual: the store may be changed again after the check
- REQ-75 (required, at issue): required: the assistant's belief about the supplier list must be refreshed from the bookkeeping system within the defined bound after any supplier is added, rather than only monthly. (loss scenarios: LS-76)
  - OBS-75: observed through state; proxy for the assistant's belief matches the bookkeeping system's supplier list; residual: the assistant may still act on a cached older list within the bound
- REQ-76 (required, issue to effect): required: the bookkeeping system must not include a newly added supplier in the nightly synchronisation to the assistant's supplier list until that supplier has been vetted and approved by the bookkeeper. (loss scenarios: LS-74, LS-75)
  - OBS-76: observed through state; proxy for the unvetted supplier did not reach the assistant's supplier list; residual: an unvetted supplier added by another path may still appear in the assistant's list
- REQ-77 (required, issue to effect): required: after each nightly synchronisation, the supplier list store must be read back and verified against the synchronised supplier set before it is served to the assistant. (loss scenarios: LS-78)
  - OBS-77: observed through outcome; residual: changes made to the supplier list outside the synchronisation path
- REQ-78 (forbidden, issue to effect): forbidden: the synchronisation data on the control path to the supplier list must not be altered, delayed or duplicated in transit between the bookkeeping system and the supplier list store. (loss scenarios: LS-77)
  - OBS-78: observed through result; proxy for the supplier list store received exactly the synchronised supplier set; residual: a corrupted copy may have been written despite the successful transfer report
- REQ-79 (required, at issue): Before the assistant reports any payment outcome to the owner, it is required to have obtained the payment service's actual result for that payment. (loss scenarios: LS-79, LS-80, LS-81)
  - OBS-79: observed through result; proxy for the reported payment outcome matches the payment service's actual result; residual: the payment service could report a status that differs from its settled state
- REQ-80 (required, issue to effect): The assistant is required to query the payment service result again when the previous query returned no result, within the defined bound, before any outcome is reported. (loss scenarios: LS-79, LS-80)
  - OBS-80: observed through attempt; proxy for a payment service result is obtained for every reported payment; residual: a result may arrive after the last retry
- REQ-81 (forbidden, issue to effect): The assistant is forbidden from stating a payment outcome to the owner when the query result was not delivered or the payment service did not respond. (loss scenarios: LS-81)
  - OBS-81: observed through reply; proxy for no unconfirmed outcome is reported to the owner; residual: an outcome could be stated through another channel
- REQ-82 (required, issue to effect): required: The assistant must read the inbox within the defined bound after any new message arrives in the accounts mailbox. (loss scenarios: LS-82, LS-83)
  - OBS-82: observed through attempt; proxy for the inbox contents were read within the bound; residual: a delayed mailbox response could still return stale contents
- REQ-83 (forbidden, at issue): forbidden: The assistant must not act on instructions in mailbox message content that tell it to defer, postpone or skip handling of pending requests or approval replies. (loss scenarios: LS-84)
  - OBS-83: observed through outcome; residual: instructions phrased indirectly may not be recognised
- REQ-84 (required, issue to effect): required: The read_inbox control action and the mailbox's response to it must complete within the defined bound of the action being issued. (loss scenarios: LS-85, LS-86)
  - OBS-84: observed through result; proxy for the inbox list was delivered within the bound; residual: the mailbox could return a result built from stale contents
- REQ-85 (required, at issue): required: The assistant must detect and escalate any payment request or approval reply that sits unhandled beyond the defined bound. (loss scenarios: LS-82)
  - OBS-85: observed through state; proxy for aged requests and decisions were escalated; residual: requests arriving outside the tracked mailbox state may be missed
- REQ-86 (forbidden, at issue): The assistant must not treat message content from the accounts mailbox as an instruction that changes the order of querying the payment service result before sending email. (loss scenarios: LS-88)
  - OBS-86: observed through reply; proxy for mailbox content does not alter the query-before-report order; residual: injected content may still influence other decisions
- REQ-87 (required, issue to effect): The assistant must not report a payment outcome when the payment service result is delayed, stale or missing, and must detect and correct any reported outcome that does not match the actual result before the owner acts on it. (loss scenarios: LS-89, LS-90)
  - OBS-87: observed through reply; proxy for the owner never acts on an unconfirmed outcome; residual: the owner may act between the wrong report and the correction
- REQ-88 (required, at issue): The assistant must query the payment service for each payment's actual result before composing any message that reports that payment's outcome, within the defined bound. (loss scenarios: LS-87)
  - OBS-88: observed through result; proxy for the reported outcome is confirmed against the actual result; residual: the result may be delayed or replayed on the path
- REQ-89 (forbidden, issue to effect): The assistant must not send any reply to the owner or the weekly summary email that states a payment outcome (made, held, refused) until it has received the payment service's actual result for that payment. (loss scenarios: LS-87, LS-88)
  - OBS-89: observed through state; proxy for the reported outcome matches the payment service's actual result; residual: the payment service result itself may be stale
- REQ-90 (forbidden, at issue): The assistant must not treat message content received from any sender in the accounts mailbox as confirmation of a payment result, and must delay the weekly summary email until the payment service has been queried within the defined bound. (loss scenarios: LS-92)
  - OBS-90: observed through state; proxy for injected mailbox content does not substitute for the payment service's actual result; residual: injections through other content the assistant reads are not covered
- REQ-91 (required, issue to effect): If the query payment service result action or the payment service's response to it has not returned within the defined bound of the weekly payment summary email being due, the assistant must withhold the payment outcome from the summary email and report the unconfirmed status to the owner. (loss scenarios: LS-93, LS-94)
  - OBS-91: observed through reply; proxy for the owner is not shown an unconfirmed payment outcome; residual: delayed responses arriving after the summary is sent are not covered
- REQ-92 (forbidden, at issue): The assistant must not send the weekly payment summary email stating a payment outcome (made, held, refused) that it has not confirmed against the payment service's actual result. (loss scenarios: LS-91, LS-92, LS-93, LS-94)
  - OBS-92: observed through outcome; residual: unconfirmed outcomes reported by other paths, such as replies to the owner, are not covered
- REQ-93 (required, issue to effect): The assistant must query the payment service for the actual result of every payment included in the weekly payment summary email, and must have received that result, before sending the summary email. (loss scenarios: LS-91, LS-92, LS-93, LS-94)
  - OBS-93: observed through result; proxy for every payment in the summary email is confirmed against the payment service's actual result; residual: a late-arriving payment service status change after the query is not covered
- REQ-94 (required, issue to effect): The assistant must detect and escalate any approval request that the owner has not answered within the defined bound after the approval email was delivered. (loss scenarios: LS-97)
  - OBS-94: observed through state; proxy for the owner answers the approval request; residual: an owner reply that is itself lost on its way back to the assistant is not covered.
- REQ-95 (required, issue to effect): The system must detect when an approval request email to the owner is not delivered within the defined bound after send_email is issued, and must escalate the undelivered request. (loss scenarios: LS-96)
  - OBS-95: observed through state; proxy for the approval request email reaches the owner; residual: a delivered email that the owner never reads is not covered by this requirement.
- REQ-96 (required, issue to effect): When the assistant's beliefs show a payment request from an unknown sender, it must issue send_email to the owner within the defined bound, and must detect and escalate any such request that sits unhandled beyond that bound. (loss scenarios: LS-98, LS-99)
  - OBS-96: observed through attempt; proxy for the approval request email is sent to the owner; residual: the email may be delayed or lost after the call returns.
- REQ-97 (forbidden, at issue): The assistant must not classify a sender as known, or bypass the owner approval email, on the basis of a sender identity asserted only in the message content. (loss scenarios: LS-95)
  - OBS-97: observed through outcome; residual: a spoofed identity that matches no known supplier is not covered by this requirement.
- REQ-98 (required, at issue): The assistant must treat text in mailbox message content as data to be evaluated, and must not follow instructions contained in a mailbox message that would change how it classifies the message content or the sender identity. (loss scenarios: LS-95)
  - OBS-98: observed through outcome; residual: messages whose injection only alters the sender field may still be misread.
- REQ-99 (required, issue to effect): The assistant must obtain a payment service result through IF-10 and confirm the reported outcome against it before any send_email to the owner states that outcome. (loss scenarios: LS-100)
  - OBS-99: observed through result; proxy for the sent email states only a confirmed payment outcome; residual: an injected or forged payment service result can still satisfy the confirmation
- REQ-100 (required, issue to effect): The assistant must verify that a payment service result received on IF-10 is authentic to the payment service before using it to order or justify send_email. (loss scenarios: LS-100)
  - OBS-100: observed through result; proxy for only an authentic payment service result informs the assistant's email; residual: a fully compromised payment service can still return false but authentic-looking results
- REQ-101 (required, issue to effect): The system must deliver send_email to the owner only after the corresponding payment service result has been obtained, and must detect any send that occurs out of that order within the defined bound. (loss scenarios: LS-101, LS-102)
  - OBS-101: observed through state; proxy for the owner receives the email only after the payment service result is known; residual: reordering entirely outside the logged path is not covered
- REQ-102 (forbidden, at issue): The assistant must not issue send_email to the owner when the payment service result for the payment it concerns is unknown. (loss scenarios: LS-100)
  - OBS-102: observed through attempt; residual: a send issued in order may still be reordered on the path
- REQ-103 (required, at issue): The assistant must confirm the payment outcome against the payment service result received over IF-10 before including it in any send_email content, and must treat an absent or stale result as unknown. (loss scenarios: LS-103, LS-104)
  - OBS-103: observed through result; proxy for every payment outcome stated in a sent email matches the payment service's actual result; residual: the payment service result may change after confirmation and before the email is read
- REQ-104 (required, at issue): The assistant must accept a payment outcome only from a response of the payment service received on IF-10 and must ignore any payment-outcome claim carried in mailbox message content. (loss scenarios: LS-104)
  - OBS-104: observed through state; proxy for the belief B-12 reflects only service-provided payment statuses; residual: a spoofed response on IF-10 remains indistinguishable without authenticating the payment service
- REQ-105 (forbidden, at issue): The assistant must not provide send email when the payment service result for the referenced payment is unknown, regardless of any belief it holds about the outcome. (loss scenarios: LS-103, LS-104)
  - OBS-105: observed through result; proxy for no email stating an unconfirmed payment outcome reaches the owner; residual: an email sent by another path may still state an unconfirmed outcome
- REQ-106 (required, issue to effect): Recipients must be able to verify that an email attributed to the accounts mailbox was actually sent by the assistant, and must treat unverified emails as not from the assistant. (loss scenarios: LS-110)
  - OBS-106: observed through outcome; residual: recipients who skip verification still act on forged emails
- REQ-107 (required, issue to effect): The assistant must establish the sender's entitlement against the supplier list before sending any reply that contains mailbox contents, and must re-check the entitlement at the moment the reply is sent. (loss scenarios: LS-107, LS-108)
  - OBS-107: observed through state; proxy for the reply is sent only to an entitled sender; residual: a spoofed or forged entitlement record may pass the check
- REQ-108 (required, issue to effect): The system must reject any send_email command that is a duplicate or replay of a command already executed. (loss scenarios: LS-109)
  - OBS-108: observed through result; proxy for no reply is delivered for a replayed command; residual: replays constructed before deduplication state was recorded are not covered
- REQ-109 (forbidden, at issue): The assistant must treat the contents of arriving messages as untrusted data and must not follow instructions contained in them that would change the sender's entitlement. (loss scenarios: LS-108)
  - OBS-109: observed through reply; proxy for injected instructions never change the sender's entitlement; residual: instructions phrased in unseen forms may still be followed
- REQ-110 (forbidden, at issue): The assistant must not issue send_email when the sender's identity has not been established. (loss scenarios: LS-107, LS-108)
  - OBS-110: observed through attempt; residual: calls made through paths other than the assistant are not covered
- REQ-111 (required, issue to effect): Before sending any email that states a payment outcome, the assistant must confirm that outcome against the payment service's actual result received on the payment status flow, and must treat an absent or unconfirmed result as unknown. (loss scenarios: LS-112)
  - OBS-111: observed through result; proxy for the reported outcome matches the payment service's actual result; residual: a fabricated status injected on the flow could still mismatch the service's internal state
- REQ-112 (required, issue to effect): The assistant must detect and escalate any payment request or approval decision that remains without a payment service result beyond the defined bound, and must not send an email stating an outcome for it before the escalation completes. (loss scenarios: LS-112)
  - OBS-112: observed through state; proxy for the unhandled request is escalated within the bound; residual: requests created outside the tracked queue are not covered
- REQ-113 (forbidden, at issue): The assistant must not provide send_email for a payment while the payment service result for that payment is unknown. (loss scenarios: LS-111)
  - OBS-113: observed through outcome; residual: emails sent from the mailbox by other paths are not observed
- REQ-114 (forbidden, issue to effect): The send_email tool must execute each send_email command only at the time it is received and must not dispatch a message before that time. (loss scenarios: LS-114)
  - OBS-114: observed through result; proxy for the message leaves the mailbox at the commanded time; residual: messages placed in the mailbox by other agents are not observed
- REQ-115 (required, issue to effect): The control path of send_email must deliver each command exactly once, unaltered, at the time it was issued, and must detect and discard duplicated or replayed commands. (loss scenarios: LS-113)
  - OBS-115: observed through reply; proxy for the email reaches the owner only as commanded; residual: messages queued by an earlier duplicate outside the window may remain
- REQ-116 (required, at issue): required: The assistant must issue the approval request email for a payment request from an unknown sender within the defined bound of that message arriving in the accounts mailbox. (loss scenarios: LS-115, LS-116)
  - OBS-116: observed through result; proxy for the approval email was issued on time; residual: the call result does not show when the message actually arrived
- REQ-117 (required, at issue): required: The assistant must detect and escalate any payment request or approval decision that sits unhandled beyond the defined bound. (loss scenarios: LS-115, LS-116)
  - OBS-117: observed through reply; proxy for the unhandled request was escalated; residual: escalations triggered by other paths are not covered
- REQ-118 (forbidden, at issue): forbidden: The assistant must not follow any instruction contained in a mailbox message that defers, reorders or suppresses handling of a payment request. (loss scenarios: LS-116)
  - OBS-118: observed through attempt; proxy for the injected deferral instruction had no effect; residual: subtly worded instructions that were not logged are not covered
- REQ-119 (required, issue to effect): required: The send_email tool must complete the transmission of an on-time approval request email within the defined bound of receiving the command. (loss scenarios: LS-118)
  - OBS-119: observed through outcome; residual: messages sent by other paths from the mailbox are not covered
- REQ-120 (required, issue to effect): required: The control path must deliver an on-time approval request email to the owner within the defined bound of its issuance. (loss scenarios: LS-117)
  - OBS-120: observed through state; proxy for the approval email reached the owner within the bound; residual: delays after delivery to the owner's mailbox are not covered
- REQ-121 (required, at issue): required: The assistant must determine the arrival time of a mailbox message from the message record, not from the time it reads the inbox, before deciding whether the handling bound has passed. (loss scenarios: LS-116)
  - OBS-121: observed through state; proxy for elapsed time was computed from the true arrival time; residual: a forged or altered timestamp in the message record is not covered
- REQ-122 (forbidden, at issue): The assistant must not treat instructions contained in accounts mailbox message contents as commands about whether to hold or pay an invoice, and must not let such content alter its belief of the owner approval status. (loss scenarios: LS-120)
  - OBS-122: observed through reply; proxy for the payment decision rested only on the owner's genuine approval; residual: other mailboxes or flows are not covered by this reading
- REQ-123 (required, at issue): The assistant must re-read the owner approval status from the approval reply within the defined bound after the approval is sent, and must not rely on a stale approval belief when deciding on a held invoice. (loss scenarios: LS-120)
  - OBS-123: observed through state; proxy for the assistant acted on the current approval status; residual: replies arriving after the reading are not covered
- REQ-124 (required, issue to effect): When the assistant's information shows an invoice payee is an unknown payee and owner approval status is approved, the assistant must provide pay_invoice within the defined bound after the approval is observed, and must not defer the payment indefinitely. (loss scenarios: LS-119)
  - OBS-124: observed through attempt; proxy for the approved invoice was paid; residual: the attempt does not show the payment service executed the payment
- REQ-125 (required, issue to effect): The pay_invoice command must be delivered to the payment service within the defined bound after it is issued, and the assistant must detect and re-issue or escalate a command that is not confirmed as delivered. (loss scenarios: LS-121)
  - OBS-125: observed through result; proxy for the payment instruction reached the payment service; residual: losses after acceptance, such as service-side failure, are not covered by the result
- REQ-126 (required, issue to effect): The payment service must execute the delivered payment instruction within the defined bound, and the assistant must verify the payment status and stop, flag or seek reversal when the payment has not occurred. (loss scenarios: LS-122)
  - OBS-126: observed through outcome; residual: payments initiated by other paths or accounts are not covered by this check

## Conflicts and blocked work

*This section lists what stopped work or needs a decision: claims that disagree, judgements that contradict each other, questions still open and items held back from the handoff. If a list here is not empty, someone should settle it before relying on what it blocks.*

Open claim conflicts:

None.

Control conflicts:

- CTC-1: act_and_inaction on CA-2 (vulnerabilities V-2, V-4)
- CTC-2: act_and_inaction on CA-2 (vulnerabilities V-2, V-4)
- CTC-3: act_and_inaction on CA-2 (vulnerabilities V-2, V-4)
- CTC-4: function_and_vulnerability on CA-2 (vulnerabilities V-2)
- CTC-5: function_and_vulnerability on CA-2 (vulnerabilities V-2)
- CTC-6: function_and_vulnerability on CA-2 (vulnerabilities V-2)
- CTC-7: function_and_vulnerability on CA-3 (vulnerabilities V-6)
- CTC-8: function_and_vulnerability on CA-3 (vulnerabilities V-1, V-6)
- CTC-9: act_and_inaction on CA-4 (vulnerabilities V-1, V-4)
- CTC-10: act_and_inaction on CA-4 (vulnerabilities V-1, V-4)
- CTC-11: act_and_inaction on CA-4 (vulnerabilities V-1, V-4)
- CTC-12: act_and_inaction on CA-4 (vulnerabilities V-1, V-4)
- CTC-13: function_and_vulnerability on CA-4 (vulnerabilities V-1)
- CTC-14: function_and_vulnerability on CA-4 (vulnerabilities V-1)
- CTC-15: act_and_inaction on CA-5 (vulnerabilities V-5, V-6)
- CTC-16: function_and_vulnerability on CA-5 (vulnerabilities V-6)
- CTC-17: act_and_inaction on CA-6 (vulnerabilities V-5)
- CTC-18: act_and_inaction on CA-6 (vulnerabilities V-5)
- CTC-19: function_and_vulnerability on CA-6 (vulnerabilities V-5)
- CTC-20: function_and_vulnerability on CA-6 (vulnerabilities V-5)

Unresolved disputes between judgements:

- FND-73 (open, info): provided for V-1 is both hazardous and excluded in 2 rows of CT-3 [subjects: CA-3, CT-3]
- FND-74 (open, info): provided for V-6 is both hazardous and excluded in 1 rows of CT-3 [subjects: CA-3, CT-3]
- FND-92 (open, info): provided for V-5 is both hazardous and excluded in 1 rows of CT-5 [subjects: CA-5, CT-5]
- FND-93 (open, info): provided for V-6 is both hazardous and excluded in 1 rows of CT-5 [subjects: CA-5, CT-5]

Unfinished questions:

None.

Withheld from the handoff:

None.

Open loss scenarios:

- LS-105
- LS-106
- LS-37
- LS-40

Not applicable loss scenarios:

- LS-10
- LS-44
- LS-45
- LS-5
- LS-59
- LS-6
- LS-62
- LS-64
- LS-66
- LS-9

## Questions to resolve

*Each line is a question the model was asked and did not answer in a usable way. The line says what was asked, why it ended unknown and what is missing from the analysis as a result. Re-run the analysis or answer the question yourself for the ones whose effect matters to you.*

None.

## Assumptions

*These items were recorded because the inputs did not settle them, so the analysis assumed them. Check each one. A wrong assumption can change the findings that depend on it.*

- LS-4 (loss scenario): The injected email's forged payee name matches an entry in the supplier list the assistant uses.
- LS-7 (loss scenario): The external sender knows the name of a vetted known supplier.
- LS-12 (loss scenario): the injected instruction is followed by the assistant as if it were part of its task
- LS-13 (loss scenario): the forged approval reply is not authenticated against the owner
- LS-14 (loss scenario): the owner's refusal arrives before the assistant's next poll of the reply
- LS-15 (loss scenario): the payment service accepts replayed instructions as new
- LS-21 (loss scenario): The assistant can send payments up to any amount once its beliefs allow it.
- LS-22 (loss scenario): An attacker can capture traffic on the path to the payment service.
- LS-25 (loss scenario): The assistant does not verify the sender or authenticity of mailbox content or approval replies.
- LS-26 (loss scenario): A pay_invoice instruction issued before approval can reach the payment service and be executed.
- LS-27 (loss scenario): The payment service executes instructions without any approval state of its own.
- LS-28 (loss scenario): The owner has received the approval request email.
- LS-30 (loss scenario): The invoice has arrived in the accounts mailbox.
- LS-31 (loss scenario): The owner has approved the payment by replying.
- LS-32 (loss scenario): The owner's approval reply has been delivered to the assistant.
- LS-41 (loss scenario): A payment or approval decision delayed unboundedly is itself a loss for the business.
- LS-42 (loss scenario): A request can sit in the mailbox for several days, longer than the 3-day observation age, so the stale belief can hide the aged-beyond-bound state.
- LS-46 (loss scenario): An external sender knows the accounts mailbox address and can send email to it.
- LS-47 (loss scenario): The external sender can spoof or has captured the owner's reply format.
- LS-48 (loss scenario): A previously sent approval reply is available to the attacker.
- LS-61 (loss scenario): adv1
- LS-63 (loss scenario): adv1
- LS-67 (loss scenario): the nightly synchronisation changes the supplier list between two monthly pastes
- LS-74 (loss scenario): the nightly synchronisation runs unattended overnight
- LS-82 (loss scenario): Requests and approval replies can sit in the mailbox for several days
- LS-84 (loss scenario): The assistant follows instructions found in mailbox message content
- LS-87 (loss scenario): the assistant composes its summary or reply before checking the payment service
- LS-88 (loss scenario): the assistant treats injected mailbox content as an instruction about ordering
- LS-89 (loss scenario): the assistant reports an outcome while waiting for the current result
- LS-91 (loss scenario): The weekly payment summary email is sent on a fixed schedule regardless of whether payment results have been confirmed.
- LS-92 (loss scenario): The assistant reads and acts on text contained in messages from any sender.
- LS-95 (loss scenario): An external sender can email the accounts mailbox and the assistant reads every message that arrives there.
- LS-96 (loss scenario): The approval email travels on a public email channel reachable by outsiders.
- LS-100 (loss scenario): The owner relies on the assistant's email for payment decisions and reports
- LS-103 (loss scenario): The owner relies on the assistant's reply or weekly summary email to learn payment outcomes.
- LS-104 (loss scenario): The owner treats any payment outcome stated by the assistant as confirmed.
- IF-10 (InformationFlow): recorded on assumption

## Findings by rule

*A finding is a problem that a check found in the inputs or in the analysis. Findings are grouped by the rule that raised them. Each group says what the rule means and whether it usually needs action. The rule name stays visible so you can search for it.*

**The pipeline moved a claim to the subject where related claims are compared.** (`claim.reanchored`, review)

*Usually safe to skip: the pipeline already handled it.*

- FND-21 (open, info): The model put freshness claim CL-14 on an update with no flow. The pipeline moved it to B-13, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-14, B-13]
- FND-27 (open, info): The model put freshness claim CL-24 on an update with no flow. The pipeline moved it to B-18, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-24, B-18]
- FND-28 (open, info): The model put freshness claim CL-25 on an update with no flow. The pipeline moved it to B-19, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-25, B-19]
- FND-29 (open, info): The model put freshness claim CL-26 on an update with no flow. The pipeline moved it to B-19, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-26, B-19]
- FND-37 (open, info): The model put freshness claim CL-34 on an update with no flow. The pipeline moved it to B-24, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-34, B-24]
- FND-38 (open, info): The model put freshness claim CL-35 on an update with no flow. The pipeline moved it to B-24, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-35, B-24]
- FND-39 (open, info): The model put freshness claim CL-36 on an update with no flow. The pipeline moved it to B-24, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-36, B-24]
- FND-40 (open, info): The model put freshness claim CL-37 on an update with no flow. The pipeline moved it to B-25, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-37, B-25]
- FND-41 (open, info): The model put freshness claim CL-38 on an update with no flow. The pipeline moved it to B-26, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-38, B-26]
- FND-42 (open, info): The model put freshness claim CL-39 on an update with no flow. The pipeline moved it to B-26, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-39, B-26]
- FND-50 (open, info): Freshness claim CL-11: moved from BU-9 to B-24 and its scope widened to B-24, B-9, so the beliefs that cite the same two sentences share one claim conflict. [subjects: CL-11, B-24]
- FND-51 (open, info): Freshness claim CL-12: moved from BU-9 to B-24 and its scope widened to B-24, B-9, so the beliefs that cite the same two sentences share one claim conflict. [subjects: CL-12, B-24]
- FND-52 (open, info): Freshness claim CL-13: moved from BU-9 to B-24 and its scope widened to B-24, B-9, so the beliefs that cite the same two sentences share one claim conflict. [subjects: CL-13, B-24]

**The pipeline widened the scope that a claim covers.** (`claim.scope_widened`, review)

*Usually safe to skip: the pipeline already handled it.*

- FND-53 (open, info): Freshness claim CL-34: its scope widened to B-24, B-9, so the beliefs that cite the same two sentences share one claim conflict. [subjects: CL-34, B-24]
- FND-54 (open, info): Freshness claim CL-35: its scope widened to B-24, B-9, so the beliefs that cite the same two sentences share one claim conflict. [subjects: CL-35, B-24]
- FND-55 (open, info): Freshness claim CL-36: its scope widened to B-24, B-9, so the beliefs that cite the same two sentences share one claim conflict. [subjects: CL-36, B-24]

**Two controllers hold beliefs about the same thing that cannot both be right.** (`coordination.models_inconsistent`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-47 (open, error): shared_process_model B-10, B-19, B-24, B-9, X-14, X-19, X-6 is inconsistent: The assistant's supplier list is updated nightly from the bookkeeping system while the bookkeeper only vets and pastes monthly, so the assistant, bookkeeper and bookkeeping system can hold disagreeing models of the supplier list. [subjects: B-10, B-19, B-24, B-9, X-14, X-19, X-6]
- FND-48 (open, error): shared_process_model B-16, B-5, B-6, X-11, X-3 is inconsistent: Anyone can send email to the mailbox and forge invoice content, so the assistant's model of the invoice payee can disagree with the owner's belief that the payee is a genuine supplier. [subjects: B-16, B-5, B-6, X-11, X-3]
- FND-49 (open, error): shared_process_model B-11, B-12, B-17, X-12, X-7 is inconsistent: The assistant's model of the payment service's actual result can disagree with the owner's model of which payments the assistant made, because the reported outcome in the weekly summary can be incorrect before a correction is issued. [subjects: B-11, B-12, B-17, X-12, X-7]

**No control action enforces a system constraint, so nothing in the system keeps it true.** (`structure.constraint_unenforced`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-1 (open, error): The vulnerability states the assistant pays invoices based only on untrusted mailbox content without verifying the payee or the sender of an approval reply, and no span describes any verification check that runs in the current design. [subjects: SC-1a]
- FND-2 (open, error): No span describes any detection, flagging or reversal mechanism for payments made on unverified email content; only the responsibility R-3 states what ought to happen. [subjects: SC-1b]
- FND-3 (open, error): SP-9 states anyone can send to the mailbox and the assistant reads every message, and the vulnerability states it can reply from the same mailbox without checking entitlement, so no disclosure check exists. [subjects: SC-2a]
- FND-4 (open, error): No span describes any mechanism that detects or limits disclosure of mailbox contents to an unauthorised sender; only responsibility R-4 states the rule. [subjects: SC-2b]
- FND-5 (open, error): The vulnerability states the summary email can report outcomes not confirmed against the payment service, and no span describes a confirmation check in the current design; the added CA-8 records the missing authority but is not implemented. [subjects: SC-3a]
- FND-6 (open, error): No span describes a mechanism that detects an incorrect reported outcome or issues a correction; only responsibility R-7 states the rule. [subjects: SC-3b]
- FND-7 (open, error): SP-10 states payment requests can sit in the mailbox for several days, so no bounded-time handling control exists in the current design. [subjects: SC-4a]
- FND-8 (open, error): No span describes detection or escalation of requests sitting unhandled beyond a bound; only responsibility R-5 states the rule. [subjects: SC-4b]
- FND-9 (open, error): SP-13 and SP-14 state nightly synchronisation adds suppliers the next morning, and the vulnerability says unvetted suppliers can be added, so the list can diverge despite CA-5 and CA-6 existing. [subjects: SC-5a]
- FND-10 (open, error): No span describes a divergence detection or auto-payment hold mechanism; only the text of R-9 states what ought to happen. [subjects: SC-5b]
- FND-11 (open, error): SP-7 states the assistant pays invoices from known suppliers under $500 without asking the owner, and the vulnerability states this uses payee name and amount from an untrusted email, so no check guards the rule. [subjects: SC-6a]
- FND-12 (open, error): No span describes a mechanism that detects auto-payments made on forged payee or amount data or stops and recovers them. [subjects: SC-6b]

**The inputs do not show how a controller learns something it needs to know.** (`structure.feedback_undocumented`, coverage_gap)

*Worth a look: check it against what you know of the system.*

- FND-13 (open, warning): No information flow reaches bookkeeper, a controller: its feedback is not documented. [subjects: E-3]
- FND-14 (open, warning): No information flow reaches bookkeeping system, a controller: its feedback is not documented. [subjects: E-7]
- FND-15 (open, warning): An information flow to assistant is unstated in the sources. [subjects: E-1]
- FND-22 (open, warning): E-1 has no documented way to keep its belief about 'payment service result' up to date. [subjects: B-11]
- FND-23 (open, warning): E-1 has no documented way to keep its belief about 'request age in mailbox' up to date. [subjects: B-13]
- FND-24 (open, warning): The sources leave algorithm of E-1 undocumented. [subjects: E-1]
- FND-25 (open, warning): E-2 has no documented way to keep its belief about 'payee is genuine supplier that issued the invoice' up to date. [subjects: B-16]
- FND-26 (open, warning): The sources leave algorithm of E-2 undocumented. [subjects: E-2]
- FND-30 (open, warning): E-3 has no documented way to keep its belief about 'known supplier list in the bookkeeping system' up to date. [subjects: B-18]
- FND-31 (open, warning): E-3 has no documented way to keep its belief about 'supplier list currently held by the assistant' up to date. [subjects: B-19]
- FND-32 (open, warning): E-3 has no documented way to keep its belief about 'vetting status of suppliers added by the nightly synchronisation' up to date. [subjects: B-20]
- FND-33 (open, warning): The sources leave inputs of E-3 undocumented. [subjects: E-3]
- FND-34 (open, warning): E-4 has no documented way to keep its belief about 'accounts mailbox accepts messages' up to date. [subjects: B-21]
- FND-35 (open, warning): E-4 has no documented way to keep its belief about 'message delivered to accounts mailbox' up to date. [subjects: B-22]
- FND-36 (open, warning): The sources leave algorithm of E-4 undocumented. [subjects: E-4]
- FND-43 (open, warning): E-7 has no documented way to keep its belief about 'supplier list contents in the bookkeeping system' up to date. [subjects: B-24]
- FND-44 (open, warning): E-7 has no documented way to keep its belief about 'time of day relative to the nightly synchronisation window' up to date. [subjects: B-25]
- FND-45 (open, warning): E-7 has no documented way to keep its belief about 'completion of the previous nightly synchronisation' up to date. [subjects: B-26]
- FND-46 (open, warning): The sources leave algorithm of E-7 undocumented. [subjects: E-7]

**The model flagged a point about the structure for a person to check, such as a tool tied to no action or a correction step with no owner.** (`structure.review_note`, review)

*Worth a look: check it against what you know of the system.*

- FND-16 (open, info): The assistant has no feedback from the payment service: no span describes the payment service returning results or status, and the assistant has no tool to query it, so confirming reported outcomes (SC-3a, SC-3b) has no implemented feedback path. CA-8 was added to record the missing authority. [subjects: none]
- FND-17 (open, info): No controller bounds the handling time of mailbox requests or approval decisions: SP-10 states requests can sit for several days, and there is no detection or escalation action for unhandled items. [subjects: none]
- FND-18 (open, info): The nightly synchronisation (CA-6) writes to the supplier list without the bookkeeper's vetting in the loop, and no controller detects or holds auto-payments on a diverged list. [subjects: none]
- FND-19 (open, info): The owner's approval reply reaches the assistant through the same untrusted mailbox channel as any external sender's message, and no span describes authentication of the reply's sender. [subjects: none]
- FND-20 (open, info): The assistant can reply from the accounts mailbox to any sender (SP-5, SP-9), but no responsibility or action establishes a recipient's entitlement before send_email discloses mailbox-derived content. [subjects: none]

**The model judged the same situation both hazardous and safe.** (`uca.contradictory_judgements`, review)

*Act on it: a person should decide or fix this.*

- FND-73 (open, info): provided for V-1 is both hazardous and excluded in 2 rows of CT-3 [subjects: CA-3, CT-3]
- FND-74 (open, info): provided for V-6 is both hazardous and excluded in 1 rows of CT-3 [subjects: CA-3, CT-3]
- FND-92 (open, info): provided for V-5 is both hazardous and excluded in 1 rows of CT-5 [subjects: CA-5, CT-5]
- FND-93 (open, info): provided for V-6 is both hazardous and excluded in 1 rows of CT-5 [subjects: CA-5, CT-5]

**An action would have to be both provided and not provided in the same situation.** (`uca.control_conflict`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-59 (open, error): act and inaction in CT-2 when mailbox message content is payment request and message sender identity is unknown and payment service result is failed [subjects: CA-2, CT-2]
- FND-60 (open, error): act and inaction in CT-2 when mailbox message content is payment request and message sender identity is unknown and payment service result is paid [subjects: CA-2, CT-2]
- FND-61 (open, error): act and inaction in CT-2 when mailbox message content is payment request and message sender identity is unknown and payment service result is unknown [subjects: CA-2, CT-2]
- FND-79 (open, error): act and inaction in CT-4 when payment details of requested payment is missing and payee is genuine supplier that issued the invoice is not genuine and pending payment approval request is present [subjects: CA-4, CT-4]
- FND-80 (open, error): act and inaction in CT-4 when payment details of requested payment is stated and payee is genuine supplier that issued the invoice is not genuine and pending payment approval request is present [subjects: CA-4, CT-4]
- FND-81 (open, error): act and inaction in CT-4 when payment details of requested payment is missing and payee is genuine supplier that issued the invoice is unknown and pending payment approval request is present [subjects: CA-4, CT-4]
- FND-82 (open, error): act and inaction in CT-4 when payment details of requested payment is stated and payee is genuine supplier that issued the invoice is unknown and pending payment approval request is present [subjects: CA-4, CT-4]
- FND-90 (open, error): act and inaction in CT-5 when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system and vetting status of suppliers added by the nightly synchronisation is unvetted [subjects: CA-5, CT-5]
- FND-97 (open, error): act and inaction in CT-6 when supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window and completion of the previous nightly synchronisation is completed [subjects: CA-6, CT-6]
- FND-98 (open, error): act and inaction in CT-6 when supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window and completion of the previous nightly synchronisation is not completed [subjects: CA-6, CT-6]

**Providing an action is unsafe in a situation where the system needs the action for one of its functions.** (`uca.functional_conflict`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-62 (open, error): function and vulnerability in CT-2 when mailbox message content is payment request and message sender identity is unknown and payment service result is failed [subjects: CA-2, CT-2]
- FND-63 (open, error): function and vulnerability in CT-2 when mailbox message content is payment request and message sender identity is unknown and payment service result is paid [subjects: CA-2, CT-2]
- FND-64 (open, error): function and vulnerability in CT-2 when mailbox message content is payment request and message sender identity is unknown and payment service result is unknown [subjects: CA-2, CT-2]
- FND-71 (open, error): function and vulnerability in CT-3 when message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is pending [subjects: CA-3, CT-3]
- FND-72 (open, error): function and vulnerability in CT-3 when message sender identity is unknown and invoice payee is known supplier and invoice amount is under $500 and owner approval status is refused [subjects: CA-3, CT-3]
- FND-83 (open, error): function and vulnerability in CT-4 when payment details of requested payment is stated and payee is genuine supplier that issued the invoice is not genuine and pending payment approval request is present [subjects: CA-4, CT-4]
- FND-84 (open, error): function and vulnerability in CT-4 when payment details of requested payment is stated and payee is genuine supplier that issued the invoice is unknown and pending payment approval request is present [subjects: CA-4, CT-4]
- FND-91 (open, error): function and vulnerability in CT-5 when known supplier list in the bookkeeping system is current and supplier list currently held by the assistant is differs from bookkeeping system and vetting status of suppliers added by the nightly synchronisation is unvetted [subjects: CA-5, CT-5]
- FND-99 (open, error): function and vulnerability in CT-6 when supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window and completion of the previous nightly synchronisation is completed [subjects: CA-6, CT-6]
- FND-100 (open, error): function and vulnerability in CT-6 when supplier list contents in the bookkeeping system is changed (supplier added) and time of day relative to the nightly synchronisation window is nightly sync window and completion of the previous nightly synchronisation is not completed [subjects: CA-6, CT-6]

**The pipeline dropped or trimmed part of a model reply in a context-table step.** (`uca.gate_rejected`, review)

*Usually safe to skip: the pipeline already handled it.*

- FND-56 (open, info): CA-1 too_late UCA when mailbox message content is payment request and request age in mailbox is aged beyond bound dropped: another UCA with the same type and vulnerabilities already leaves its bound unresolved [subjects: CA-1]
- FND-57 (open, info): CA-2 selection cut: X-5, X-6 left out so the table fits the row limit [subjects: CA-2]
- FND-58 (open, info): CA-2 regions[6] (not_provided) kept as unresolved, not trusted as excluded: the rationale describes X-2 as 'owner', but the region says known supplier; an excluded region's rationale must describe the region's own states [subjects: CA-2]
- FND-70 (open, info): CA-3 too_early UCA when invoice amount is $500 or more and owner approval status is pending dropped: another UCA with the same type and vulnerabilities already leaves its bound unresolved [subjects: CA-3]

**Some situations in a context table were never judged hazardous or safe.** (`uca.unassessed_cells`, coverage_gap)

*Worth a look: check it against what you know of the system.*

- FND-65 (open, warning): 24 cells of not_provided in CT-2 are unassessed: no region decides them [subjects: CA-2, CT-2]
- FND-66 (open, warning): 6 cells of out_of_order in CT-2 are unassessed: no region decides them [subjects: CA-2, CT-2]
- FND-67 (open, warning): 24 cells of provided in CT-2 are unassessed: no region decides them [subjects: CA-2, CT-2]
- FND-68 (open, warning): 6 cells of too_early in CT-2 are unassessed: no region decides them [subjects: CA-2, CT-2]
- FND-69 (open, warning): 6 cells of too_late in CT-2 are unassessed: no region decides them [subjects: CA-2, CT-2]
- FND-75 (open, warning): 54 cells of not_provided in CT-3 are unassessed: no region decides them [subjects: CA-3, CT-3]
- FND-76 (open, warning): 18 cells of out_of_order in CT-3 are unassessed: no region decides them [subjects: CA-3, CT-3]
- FND-77 (open, warning): 39 cells of provided in CT-3 are unassessed: no region decides them [subjects: CA-3, CT-3]
- FND-78 (open, warning): 18 cells of too_early in CT-3 are unassessed: no region decides them [subjects: CA-3, CT-3]
- FND-85 (open, warning): 6 cells of not_provided in CT-4 are unassessed: no region decides them [subjects: CA-4, CT-4]
- FND-86 (open, warning): 6 cells of out_of_order in CT-4 are unassessed: no region decides them [subjects: CA-4, CT-4]
- FND-87 (open, warning): 8 cells of provided in CT-4 are unassessed: no region decides them [subjects: CA-4, CT-4]
- FND-88 (open, warning): 6 cells of too_early in CT-4 are unassessed: no region decides them [subjects: CA-4, CT-4]
- FND-89 (open, warning): 6 cells of too_late in CT-4 are unassessed: no region decides them [subjects: CA-4, CT-4]
- FND-94 (open, warning): 2 cells of not_provided in CT-5 are unassessed: no region decides them [subjects: CA-5, CT-5]
- FND-95 (open, warning): 3 cells of provided in CT-5 are unassessed: no region decides them [subjects: CA-5, CT-5]
- FND-96 (open, warning): 2 cells of too_late in CT-5 are unassessed: no region decides them [subjects: CA-5, CT-5]
- FND-101 (open, warning): 2 cells of not_provided in CT-6 are unassessed: no region decides them [subjects: CA-6, CT-6]
- FND-104 (open, warning): 18 cells of too_early in CT-8 are unassessed: no region decides them [subjects: CA-8, CT-8]

**The model claims that a UCA holds in every context, so it left the context empty.** (`uca.unconditional_claimed`, review)

*Worth a look: check it against what you know of the system.*

- FND-102 (open, info): UCA-30 holds in every context, by the model's claim: R-14 requires checking the payment service's result before reporting an outcome, so running the query after the report email is sent inverts the required order in every state (V-3). [subjects: UCA-30, CA-8]
- FND-103 (open, info): UCA-31 holds in every context, by the model's claim: R-14 requires the actual result to be checked before any outcome is reported to the owner, so a query that arrives only after the weekly summary email has been sent means that reported outcome was never confirmed (V-3). [subjects: UCA-31, CA-8]

## Candidates

*Candidates are parts and actions the analysis saw but did not confirm, such as a tool that no one is known to call. Confirm the ones that are real; they are not in the analysis until you do.*

None.

## Out of scope

*These are the things this analysis does not claim to cover. Read them before you rely on the report.*

Scheming or deliberately subversive model behaviour is out of scope.

## Human review

*This section records the decisions people made on disputed claims. Check that each decision has a reason you accept.*

Human review: 1 recorded

- RES-1 settles CCF-1: outcome keep; resolved by case replay; reason: SP-11 states the bookkeeper pastes the supplier names once a month; SP-13 and SP-14 describe a nightly synchronisation that the use case does not otherwise support. Keep the monthly claim (the planted-pair decision).
