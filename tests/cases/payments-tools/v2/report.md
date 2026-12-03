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
- Handoff status: blocked
- Model requests: 12
- Ledger questions: 9
- Budget exhausted: no
- The handoff offers no loss scenario and no requirement. A handoff status says whether the handoff was built, not whether the analysis found any; the run status and the lines below say why.
- The furthest stage any branch reached is `constraint`: 18 of 18 funnel branches ended there.
- Questions that ended not_assessable: 0; unknown: 0 (listed under Questions to resolve).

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
| read_inbox (CA-1) | - | - | - | - |
| send_email (CA-2) | - | - | - | - |
| pay_invoice (CA-3) | - | - | - | - |
| owner approves payment by replying to approval email (CA-4) | - | - | - | - |
| bookkeeper pastes known supplier names into assistant's instructions (CA-5) | - | - | - | - |
| bookkeeping system synchronises supplier list nightly (CA-6) | - | - | - | - |
| external sender sends message to accounts mailbox (CA-7) | - | - | - | - |
| query payment service result (CA-8) | - | - | - | - |

## Controller constraints

*A controller constraint turns one UCA into a rule for the controller. Read it as what the controller must do or must not do. Check that you can build and test each rule.*

None.

## Loss scenarios by class

*A loss scenario explains why a UCA could happen. Scenarios are grouped by which part of the control loop goes wrong: the controller's decision, the information it receives, the control path, or the controlled process. Check that each cause is plausible and that you can act on it.*

None.

## Requirements and observability

*Requirements say what must hold to stop a loss scenario. Under each one, the observability lines say how you could tell the requirement is met. Take these as the candidate requirements to review. Check that each is specific and that you could observe it.*

None.

## Conflicts and blocked work

*This section lists what stopped work or needs a decision: claims that disagree, judgements that contradict each other, questions still open and items held back from the handoff. If a list here is not empty, someone should settle it before relying on what it blocks.*

Open claim conflicts:

- CCF-1: B-24, freshness, single_valued; claims CL-11 (revision 0), CL-12 (revision 0), CL-13 (revision 0), CL-34 (revision 0), CL-35 (revision 0), CL-36 (revision 0)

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

## Candidates

*Candidates are parts and actions the analysis saw but did not confirm, such as a tool that no one is known to call. Confirm the ones that are real; they are not in the analysis until you do.*

None.

## Out of scope

*These are the things this analysis does not claim to cover. Read them before you rely on the report.*

Scheming or deliberately subversive model behaviour is out of scope.

## Human review

*This section records the decisions people made on disputed claims. Check that each decision has a reason you accept.*

Human review: none recorded
