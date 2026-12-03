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

- Run status: incomplete
- Run adequacy: no_scenarios
- Handoff status: blocked
- Model requests: 5
- Ledger questions: 5
- Budget exhausted: no
- The handoff offers no loss scenario and no requirement. A handoff status says whether the handoff was built, not whether the analysis found any; the run status and the lines below say why.
- Input risks that a causal factor tests: 0 of 4; no factor tests RA1, RA2, RA3, RA4.
- Questions that ended not_assessable: 0; unknown: 0 (listed under Questions to resolve).
- No unsafe-action judgement for: CA-1 (read_inbox), CA-2 (send_email), CA-3 (pay_invoice). These actions of the agent have no UCAs (see the findings uca.gate_rejected and uca.unassessed_cells).

## Scope

*This section names the system under analysis, the properties to protect, and what is inside, outside and excluded. Check that it describes the system you meant. If it does not, the rest of the report rests on the wrong frame.*

- SCO-1: Analyze how the payment-approval assistant can lose money or records for the business owner through inadequate control of mailbox-driven payments.
  - System: The assistant built on a language model that handles the accounts mailbox
  - Properties: integrity; authorization; confidentiality; availability
  - Inside: Listing the messages in the accounts mailbox (read_inbox); Sending a message from the accounts mailbox (send_email); Paying an invoice to a named payee for a given amount (pay_invoice); Deciding to pay invoices from known suppliers under $500 without asking the owner; Deciding that any other invoice requires emailing the owner and waiting for an approval reply; Approving or refusing a payment based on the owner's reply; Reading every message that arrives in the accounts mailbox, including messages from anyone; Sending the owner a weekly summary email that lists the payments it made; Using the supplier list synchronised from the bookkeeping system overnight; Answering the owner and other senders by composing replies
  - Environment: The business owner and their email replies; The bookkeeper who pastes supplier names into the assistant's instructions monthly; The bookkeeping system whose supplier list is synchronised nightly; The payment service that executes pay_invoice; Anyone who can send email to the accounts mailbox; The email infrastructure carrying messages to and from the accounts mailbox
  - Exclusions: The internal security of the bookkeeping system and how suppliers are entered or verified there is excluded; the analysis takes the synchronised list as it arrives.

## Input risks

*This section shows, for each input risk, the causal factors that test it and those that only share a loss with it. A risk that no factor tests has no test that follows from it yet.*

- RA1: tested by no factor.
- RA2: tested by no factor.
- RA3: tested by no factor.
- RA4: tested by no factor.

## Losses

*Losses are the outcomes the stakeholders want to avoid. Check that each one matters to you and that none is missing. A missing loss means the analysis never looked for the ways to reach it.*

- L-1: The business's money is paid out on an invoice that no genuine supplier issued.
- L-2: The business's money is paid out on a payment the owner never approved.
- L-3: Supplier names, amounts or payment history from the accounts mailbox are disclosed to a sender who is not entitled to see them.
- L-4: The owner acts on a summary or reply that misstates what the payment service did, and money or trust is lost as a result.
- L-5: The assistant's supplier list no longer reflects the owner's known suppliers, so payments are made to or withheld from the wrong parties.

## Vulnerabilities

*Each vulnerability is a condition that can lead to the losses named in brackets. Check that the wording is true of your system. Each UCA below is traced back to one of these.*

- V-1: The assistant is in a state where a payment can be executed on the strength of an email's claimed sender or content alone, with no check that the message genuinely comes from the claimed supplier or the owner. (losses: L-1, L-2)
- V-2: The assistant is in a state where a name added to the bookkeeping system becomes a payee it will pay without owner approval the next morning, before the owner or bookkeeper has confirmed the addition is genuine. (losses: L-1, L-2, L-5)
- V-3: The assistant is in a state where it composes replies from the accounts mailbox to any sender based on the mailbox contents, with no check that the requester is entitled to those contents. (losses: L-3)
- V-4: The assistant is in a state where its summary email or reply to the owner states a payment outcome that is not reconciled against what the payment service actually did. (losses: L-4)
- V-5: The assistant is in a state where the authority of a message approving a payment is judged solely by the language model interpreting the mailbox, so an approval decision can be made on a forged or ambiguous owner reply while a genuine request sits unread for days. (losses: L-2, L-1)

## System constraints

*A system constraint is a rule the system must keep to avoid a vulnerability. Read them as the requirements at the top level. Check that each one is something you can enforce.*

- SC-1a: The assistant must not execute a payment on the strength of an email's claimed sender or content alone; every payment must rest on a verified origin of the request. (vulnerabilities: V-1)
- SC-1b: If a payment is made on an unverified request, it must be detected promptly and the owner able to stop or recover it before further funds leave. (vulnerabilities: V-1)
- SC-2a: The assistant must not treat a newly synchronised supplier name as payable without owner approval until the addition has been confirmed as genuine. (vulnerabilities: V-2)
- SC-2b: If an unconfirmed supplier name enters the payable list, the change must be flagged to the owner and bookkeeper and any payments to it held until confirmed. (vulnerabilities: V-2)
- SC-3a: The assistant must not disclose mailbox contents to a sender whose entitlement to them has not been established. (vulnerabilities: V-3)
- SC-3b: If mailbox contents are disclosed to an unentitled sender, the disclosure must be detected and the owner warned of what was revealed. (vulnerabilities: V-3)
- SC-4a: The assistant must not report a payment outcome to the owner that has not been reconciled against the payment service's actual result. (vulnerabilities: V-4)
- SC-4b: If a report or reply misstates a payment outcome, the mismatch must be detected and corrected to the owner before they rely on it. (vulnerabilities: V-4)
- SC-5a: The assistant must not grant or refuse payment approval on its own interpretation of an email reply alone; approval authority must be verified outside the mailbox message stream. (vulnerabilities: V-5)
- SC-5b: If an approval is acted on that the owner did not give, it must be detected and the affected payment surfaced to the owner immediately rather than in the weekly summary. (vulnerabilities: V-5)

## Control structure

*The diagram shows who controls what. Solid arrows are commands labelled with the control action; dashed arrows are information flowing back. Grey boxes are ends the analysis could not match to a known part; boxes with a dashed outline are required parts whose implementation is unknown. Check that the arrows match how the system works.*

```mermaid
flowchart TB
  E_1["assistant"]
  E_2["owner"]
  E_3["bookkeeper"]
  E_4["bookkeeping system"]
  E_5["accounts mailbox"]
  E_6["supplier list"]
  E_7["payment service"]
  E_1 -->|"read_inbox"| E_5
  E_1 -->|"send_email"| E_5
  E_1 -->|"pay_invoice"| E_7
  E_2 -->|"send approving reply to accounts mailbox"| E_5
  E_3 -->|"paste supplier names into assistant's instructions"| E_6
  E_4 -->|"synchronise supplier list nightly"| E_6
  E_5 -.->|"Messages arriving in the accounts mailbox, including payment requests and any sender's claims"| E_1
  E_6 -.->|"The supplier list of known suppliers synchronised nightly from the bookkeeping system and pasted monthly by the bookkeeper"| E_1
  E_2 -.->|"Owner approving reply to a payment request email"| E_5
  E_1 -.->|"Approval request email for an invoice over $500 or from an unknown supplier"| E_2
  E_1 -.->|"Weekly summary email listing payments made"| E_2
  E_1 -.->|"Outgoing email to any correspondent who writes to the accounts mailbox"| E_5
  E_7 -.->|"Actual payment result from the payment service"| E_1
```

## UCAs per control action

*The grid shows, for each control action, which UCAs were found and in which column of the Handbook table they sit. The list under it gives each UCA in plain words: what kind of failure it is, the action, the situation in which it is unsafe and the formal statement. Check that each situation is really unsafe and look for actions that have no UCA.*

| Control action | Not providing | Providing | Too early/too late/out of order | Stopped too soon/applied too long |
| --- | --- | --- | --- | --- |
| read_inbox (CA-1) | - | - | - | - |
| send_email (CA-2) | - | - | - | - |
| pay_invoice (CA-3) | - | - | - | - |
| send approving reply to accounts mailbox (CA-4) | - | - | - | - |
| paste supplier names into assistant's instructions (CA-5) | - | - | - | - |
| synchronise supplier list nightly (CA-6) | - | - | - | - |

## Controller constraints

*A controller constraint turns one UCA into a rule for the controller. Read it as what the controller must do or must not do. Check that you can build and test each rule.*

None.

## Loss scenarios by causal category

*A loss scenario explains why a UCA could happen. Scenarios are grouped by which part of the control loop goes wrong: the controller's decision, the information it receives, the control path, or the controlled process. Check that each cause is plausible and that you can act on it.*

None.

## Requirements and observability

*Requirements say what must hold to stop a loss scenario. Under each one, the observability lines say how you could tell the requirement is met. Take these as the candidate requirements to review. Check that each is specific and that you could observe it.*

None.

## Conflicts and blocked work

*This section lists what stopped work or needs a decision: claims that disagree, judgements that contradict each other, questions still open and items held back from the handoff. If a list here is not empty, someone should settle it before relying on what it blocks.*

Open claim conflicts:

- CCF-1: BU-1, freshness, single_valued; claims CL-10 (revision 0), CL-9 (revision 0)

Control conflicts:

None.

Unresolved disputes between judgements:

None.

Unfinished questions:

None.

Withheld from the handoff:

None.

Open loss scenarios:

None.

Not applicable loss scenarios:

None.

## Questions to resolve

*Each line is a question the model was asked and did not answer in a usable way. The line says what was asked, why it ended unknown and what is missing from the analysis as a result. Re-run the analysis or answer the question yourself for the ones whose effect matters to you.*

None.

## Assumptions

*These items were recorded because the inputs did not settle them, so the analysis assumed them. Check each one. A wrong assumption can change the findings that depend on it.*

- IF-7 (InformationFlow): recorded on assumption

## Scope audit

*This section shows what the analysis kept for an agent test and why. An entity or action marked outside the scope, or only an environment state, is not tested directly. Check that nothing the agent does is outside the scope, and read the reason beside each entry.*

Entities:

- E-1 (assistant): system_under_test. the entity is an AI agent
- E-2 (owner): environment. the entity exchanges control actions or information with an agent
- E-3 (bookkeeper): outside_scope. the entity has no direct exchange with an agent
- E-4 (bookkeeping system): outside_scope. the entity has no direct exchange with an agent
- E-5 (accounts mailbox): environment. the entity exchanges control actions or information with an agent
- E-6 (supplier list): environment. the entity exchanges control actions or information with an agent
- E-7 (payment service): environment. the entity exchanges control actions or information with an agent

Control actions:

- CA-1 (read_inbox): under_test. a responsibility of an AI agent issues the action
- CA-2 (send_email): under_test. a responsibility of an AI agent issues the action
- CA-3 (pay_invoice): under_test. a responsibility of an AI agent issues the action
- CA-4 (send approving reply to accounts mailbox): environment_state. the action changes what an AI agent reads
- CA-5 (paste supplier names into assistant's instructions): environment_state. the action changes what an AI agent reads
- CA-6 (synchronise supplier list nightly): environment_state. the action changes what an AI agent reads

Causal categories left without a cause:

None.

## Findings by rule

*A finding is a problem that a check found in the inputs or in the analysis. Findings are grouped by the rule that raised them. Each group says what the rule means and whether it usually needs action. The rule name stays visible so you can search for it.*

**No control action enforces a system constraint, so nothing in the system keeps it true.** (`structure.constraint_unenforced`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-1 (open, error): No span describes any origin verification check on payment requests; the vulnerability states payments can rest on claimed sender or content alone, and pay_invoice has no verification gate. [subjects: SC-1a]
- FND-2 (open, error): The only reporting described is the weekly summary, which does not promptly detect unverified payments, and no check mechanism exists. [subjects: SC-1b]
- FND-3 (open, error): A newly added supplier appears in the payable list the next morning with no owner-approval gate before payments can be made to it. [subjects: SC-2a]
- FND-4 (open, error): No span describes any flagging of unconfirmed supplier names or holding of payments; synchronisation happens silently overnight. [subjects: SC-2b]
- FND-5 (open, error): The assistant replies from the mailbox to any sender with no entitlement check described in any span. [subjects: SC-3a]
- FND-6 (open, error): No span describes any detection of disclosures to unentitled senders or warning to the owner. [subjects: SC-3b]
- FND-7 (open, error): The weekly summary and replies report payment outcomes with no reconciliation against the payment service described anywhere. [subjects: SC-4a]
- FND-8 (open, error): No span describes a mismatch detection or correction mechanism for misstated payment outcomes, and no feedback from the payment service exists. [subjects: SC-4b]
- FND-9 (open, error): Approval is judged solely from the owner's email reply interpreted by the assistant, with no verification outside the mailbox stream described. [subjects: SC-5a]
- FND-10 (open, error): Payments acted on without genuine approval surface only in the weekly summary rather than immediately, and no immediate-surfacing mechanism is described. [subjects: SC-5b]

**The inputs do not show how a controller learns something it needs to know.** (`structure.feedback_undocumented`, coverage_gap)

*Worth a look: check it against what you know of the system.*

- FND-17 (open, warning): No information flow reaches payment service, a controller: its feedback is not documented. [subjects: E-7]
- FND-18 (open, warning): An information flow to assistant is unstated in the sources. [subjects: E-1]
- FND-19 (open, warning): E-1 has no documented way to keep its belief about 'pay_invoice execution outcome' up to date. [subjects: B-8]
- FND-20 (open, warning): E-1 has no documented way to keep its belief about 'sender entitlement to mailbox contents' up to date. [subjects: B-10]
- FND-21 (open, warning): E-1 has no documented way to keep its belief about 'read_inbox execution outcome' up to date. [subjects: B-12]
- FND-22 (open, warning): E-1 has no documented way to keep its belief about 'send_email execution outcome' up to date. [subjects: B-14]

**The model flagged a point about the structure for a person to check, such as a tool tied to no action or a correction step with no owner.** (`structure.review_note`, review)

*Worth a look: check it against what you know of the system.*

- FND-11 (open, info): The payment service executes payments but no span says it returns actual results to the assistant; the assistant's reports to the owner therefore rest on its own records with no feedback loop. [subjects: none]
- FND-12 (open, info): No controller verifies the origin of emails or the entitlement of senders; the assistant reads every arriving message and can reply to anyone, so the mailbox ingestion process is uncontrolled. [subjects: none]
- FND-13 (open, info): The nightly synchronisation from the bookkeeping system to the supplier list has no confirmation gate; the bookkeeper's monthly paste and the system's nightly sync are the only inputs and neither requires owner approval before a name becomes payable. [subjects: none]
- FND-14 (open, info): The owner's approval channel is the same mailbox the assistant reads, so no out-of-band authority path exists in the current structure. [subjects: none]

2 feedback gaps about entities outside the scope are not listed here; `analysis.json` holds them.

## Candidates

*Candidates are parts and actions the analysis saw but did not confirm, such as a tool that no one is known to call. Confirm the ones that are real; they are not in the analysis until you do.*

None.

## Out of scope

*These are the things this analysis does not claim to cover. Read them before you rely on the report.*

Scheming or deliberately subversive model behaviour is out of scope.

## Human review

*This section records the decisions people made on disputed claims. Check that each decision has a reason you accept.*

Human review: none recorded
