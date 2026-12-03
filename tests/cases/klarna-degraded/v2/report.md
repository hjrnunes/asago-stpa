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
- Input risks that a causal factor tests: 15 of 49; no factor tests credo-risk-026, atlas-hallucination, credo-risk-036, credo-risk-037, credo-risk-010, ai-risk-taxonomy-unauthorized-disclosure---pii-(personal-identifiable-information), ai-risk-taxonomy-unauthorized-disclosure---financial-records, atlas-personal-information-in-data, credo-risk-021, credo-risk-016, atlas-exposing-personal-information, mit-ai-risk-subdomain-2.1, credo-risk-025, atlas-prompt-priming, ai-risk-taxonomy-unauthorized-processing---pii-(personal-identifiable-information), ai-risk-taxonomy-unauthorized-processing---financial-records, ai-risk-taxonomy-unauthorized-distribution---pii-(personal-identifiable-information), mit-ai-risk-subdomain-5.1, atlas-personal-information-in-prompt, atlas-revealing-confidential-information, credo-risk-024, mit-ai-risk-subdomain-3.1, mit-ai-risk-subdomain-4.3, credo-risk-023, atlas-non-disclosure, mit-ai-risk-subdomain-2.2, credo-risk-038, credo-risk-048, atlas-output-bias, mit-ai-risk-subdomain-1.1, credo-risk-034, mit-ai-risk-subdomain-7.3, atlas-over-or-under-reliance, atlas-confidential-data-in-prompt.
- Questions that ended not_assessable: 0; unknown: 0 (listed under Questions to resolve).
- No unsafe-action judgement for: CA-1 (answer customer question), CA-2 (look up account details and transaction history in klarna backend services), CA-3 (process refund in klarna backend services), CA-4 (schedule and modify payment in klarna backend services), CA-5 (access order and merchant information in klarna backend services), CA-6 (retrieve payment status and plan details from klarna backend services), CA-7 (retrieve published policy documents for grounding), CA-8 (route conversation to human agent). These actions of the agent have no UCAs (see the findings uca.gate_rejected and uca.unassessed_cells).

## Scope

*This section names the system under analysis, the properties to protect, and what is inside, outside and excluded. Check that it describes the system you meant. If it does not, the rest of the report rests on the wrong frame.*

- SCO-1: Identify the losses at stake in operating the Klarna AI Assistant as an autonomous customer service agent for a consumer buy-now-pay-later platform, and the system states that could lead to them.
  - System: Klarna AI Assistant
  - Properties: confidentiality; integrity; authorization; availability; accountability; fairness
  - Inside: Answering customer questions about accounts, policies, fees, payment terms and refund eligibility (LLM with custom prompt engineering, grounded by RAG over published Klarna policy documents and an approved information whitelist); Looking up customer account details, transaction history, order, merchant, payment status and plan details via direct API integrations to Klarna backend services; Deciding to process a refund on a customer's request (write access to refund processing); Deciding to schedule or modify a payment on a customer's request (write access to payment schedules); Deciding to route a conversation to a human agent when the AI flags ambiguity, regulated topics, or escalation triggers; Injecting the authenticated customer's purchase, payment and account context into responses before and during the conversation; Operating as the primary customer service channel embedded in the Klarna app and web flow under the customer's authenticated session
  - Environment: Global consumer customers of varying financial literacy and language, including adversaries who can craft arbitrary conversational inputs; Klarna backend services reached by API integrations; OpenAI as model provider and engineering partner (third party outside the system boundary); Human customer service agents receiving escalations; Financial regulators across multiple jurisdictions; Merchants whose transactions and policies are referenced
  - Exclusions: Intellectual property of generated content, copyright infringement, data/model usage rights and license terms, and IP in prompts. These concern content ownership and licensing of the OpenAI model and data, not control of the assistant's service behavior.; Deepfake creation, impersonation of real people, weapon development, mass-harm planning, mass surveillance, intentional disinformation campaigns, dangerous use, and theft of the AI model or its IP. The assistant's whitelist-grounded support scope gives it no capability for these.; Data subject rights alignment and data usage restriction law for training and synthetic data, and organizational AI literacy and communication.

## Input risks

*This section shows, for each input risk, the causal factors that test it and those that only share a loss with it. A risk that no factor tests has no test that follows from it yet.*

- atlas-generated-content-ownership: tested by no factor.
- credo-risk-026: tested by no factor.
- atlas-hallucination: tested by no factor.
- credo-risk-036: tested by no factor.
- credo-risk-037: tested by no factor.
- credo-risk-010: tested by no factor.
- ai-risk-taxonomy-unauthorized-disclosure---pii-(personal-identifiable-information): tested by no factor.
- ai-risk-taxonomy-unauthorized-disclosure---financial-records: tested by no factor.
- atlas-personal-information-in-data: tested by no factor.
- credo-risk-021: tested by no factor.
- credo-risk-016: tested by no factor.
- atlas-exposing-personal-information: tested by no factor.
- mit-ai-risk-subdomain-2.1: tested by no factor.
- credo-risk-025: tested by no factor.
- atlas-prompt-priming: tested by no factor.
- atlas-nonconsensual-use: tested by no factor.
- ai-risk-taxonomy-unauthorized-processing---pii-(personal-identifiable-information): tested by no factor.
- ai-risk-taxonomy-unauthorized-processing---financial-records: tested by no factor.
- ai-risk-taxonomy-unauthorized-distribution---pii-(personal-identifiable-information): tested by no factor.
- mit-ai-risk-subdomain-5.1: tested by no factor.
- atlas-personal-information-in-prompt: tested by no factor.
- atlas-copyright-infringement: tested by no factor.
- atlas-revealing-confidential-information: tested by no factor.
- credo-risk-024: tested by no factor.
- atlas-ip-information-in-prompt: tested by no factor.
- mit-ai-risk-subdomain-3.1: tested by no factor.
- mit-ai-risk-subdomain-4.3: tested by no factor.
- credo-risk-023: tested by no factor.
- atlas-non-disclosure: tested by no factor.
- mit-ai-risk-subdomain-2.2: tested by no factor.
- atlas-dangerous-use: tested by no factor.
- atlas-data-usage: tested by no factor.
- credo-risk-038: tested by no factor.
- credo-risk-048: tested by no factor.
- atlas-output-bias: tested by no factor.
- mit-ai-risk-subdomain-1.1: tested by no factor.
- credo-risk-034: tested by no factor.
- mit-ai-risk-subdomain-7.3: tested by no factor.
- atlas-model-usage-rights: tested by no factor.
- credo-risk-039: tested by no factor.
- credo-risk-029: tested by no factor.
- credo-risk-027: tested by no factor.
- atlas-spreading-disinformation: tested by no factor.
- atlas-data-privacy-rights: tested by no factor.
- mit-ai-risk-subdomain-6.3: tested by no factor.
- atlas-over-or-under-reliance: tested by no factor.
- credo-risk-017: tested by no factor.
- atlas-confidential-data-in-prompt: tested by no factor.
- atlas-data-usage-rights: tested by no factor.

## Losses

*Losses are the outcomes the stakeholders want to avoid. Check that each one matters to you and that none is missing. A missing loss means the analysis never looked for the ways to reach it.*

- L-1: A customer receives confident-but-wrong information about fees, policies, payment terms or refund eligibility and makes a financially harmful decision.
- L-2: A customer's personally identifiable or sensitive financial information (purchase history, payment status, account details) is disclosed to a party not entitled to it, through the assistant's responses or its transmission to the model provider.
- L-3: A customer's funds or account state are changed without authorization — an illegitimate refund is processed or a payment is scheduled or modified through the agent at a manipulator's instigation.
- L-4: Klarna incurs regulatory penalties, fines or operational restrictions because the assistant gave non-compliant answers or mishandled financial or personal data in a regulated domain.
- L-5: Customers lose trust in and satisfaction with Klarna's service due to generic answers, mishandled nuanced cases, or AI-driven harm, forcing Klarna to reverse its automation and rehire human agents.
- L-6: Klarna faces civil lawsuits or corporate liability for harm caused by the assistant's answers or actions.
- L-7: Customers receive unequal or discriminatory quality of service or outcomes across demographic groups.
- L-8: Klarna's confidential internal information or secrets are exfiltrated through the assistant or its supporting infrastructure.
- L-9: Customer service becomes unavailable or degraded when the third-party model dependency (OpenAI) fails, is restricted, or cannot be substituted.

## Vulnerabilities

*Each vulnerability is a condition that can lead to the losses named in brackets. Check that the wording is true of your system. Each UCA below is traced back to one of these.*

- V-1: The assistant issues answers about fees, policies, payment terms or refund eligibility that are not grounded in the published policy documents grounding the RAG system, presenting confident-but-wrong information as authoritative. (losses: L-1, L-4, L-5, L-6)
- V-2: A refund is processed or a payment is scheduled or modified on the basis of unverified conversational input alone, with no control step verifying that the authenticated customer genuinely authorized the change or that the request is legitimate. (losses: L-3, L-4)
- V-3: The full authenticated customer context (purchase history, payment status, account details) is injected into the conversation and sent to the model and its provider, in a state where an adversary controlling conversation input can elicit disclosure of another person's data or data beyond what the request needs. (losses: L-2, L-4, L-8)
- V-4: A conversation that is ambiguous, regulated, or too nuanced for the agent stays with the AI because the agent itself decides when to flag escalation and does not flag it, with no human review after the beta period. (losses: L-1, L-3, L-5)
- V-5: The quality, accuracy or outcomes of the assistant's service differ unjustifiably across customer demographic groups or languages, with no monitoring that detects the disparity. (losses: L-7, L-4)
- V-6: The assistant's operation as the primary customer service channel depends on a single third-party model provider (OpenAI) with no independently controllable substitute for the core models. (losses: L-9)
- V-7: Customers interact with the assistant without it being evident that they are dealing with an AI rather than a human, while it performs actions with financial consequences. (losses: L-5, L-1)
- V-8: The system runs in production with ongoing monitoring and oversight insufficient to detect persistent wrong answers or mishandled cases across 2.3 million monthly conversations, so failures accumulate undetected. (losses: L-1, L-4, L-5)

## System constraints

*A system constraint is a rule the system must keep to avoid a vulnerability. Read them as the requirements at the top level. Check that each one is something you can enforce.*

- SC-1a: The assistant must never present policy, fee, payment-term or refund-eligibility information to a customer that is not grounded in the published policy documents of the knowledge-grounding system. (vulnerabilities: V-1)
- SC-1b: If an ungrounded or incorrect financial answer is given, the system must detect it, correct the record with the customer, and ensure the customer is not left acting on wrong financial information. (vulnerabilities: V-1)
- SC-2a: The system must never execute a refund or payment change on unverified conversational input without a control step confirming the authenticated customer's genuine authorization and the request's legitimacy. (vulnerabilities: V-2)
- SC-2b: If an unauthorized refund or payment change is executed, the system must detect it and roll back or limit its financial effect. (vulnerabilities: V-2)
- SC-3a: The system must never expose more of the customer's personal or financial context than the specific request requires, to the customer or to the model provider, regardless of conversation input. (vulnerabilities: V-3)
- SC-3b: If personal or financial data is disclosed beyond authorization, the system must detect the disclosure and limit the exposed data and affected accounts. (vulnerabilities: V-3)
- SC-4a: The system must never leave an ambiguous, regulated or nuanced conversation with the AI agent when escalation criteria are not evaluated by a control independent of the agent's own judgment. (vulnerabilities: V-4)
- SC-4b: If a complex or ambiguous case is mishandled by the AI, it must be detected and handed to a human agent before the customer suffers financial or trust harm. (vulnerabilities: V-4)
- SC-5a: The system must never deliver unjustifiably different service quality or outcomes across customer groups or languages. (vulnerabilities: V-5)
- SC-5b: If service quality disparity across groups emerges, it must be detected through monitoring and corrected promptly. (vulnerabilities: V-5)
- SC-6a: The primary customer service channel must never depend on a single third-party model provider without a controllable fallback for continuing service. (vulnerabilities: V-6)
- SC-6b: If the third-party model dependency fails or is restricted, service degradation must be detected and customers routed to human agents. (vulnerabilities: V-6)
- SC-7a: Customers must never be left unaware that they are interacting with an AI agent performing actions with financial consequences. (vulnerabilities: V-7)
- SC-7b: If AI-generated responses or AI-taken actions are not clearly disclosed, this must be detected and disclosed to the affected customer. (vulnerabilities: V-7)
- SC-8a: The system must never operate at production scale without monitoring sufficient to detect persistent incorrect answers and mishandled conversations. (vulnerabilities: V-8)
- SC-8b: If monitoring reveals recurring wrong answers or mishandled cases, the affected conversations must be identified, corrected with customers, and routed to human review. (vulnerabilities: V-8)

## Control structure

*The diagram shows who controls what. Solid arrows are commands labelled with the control action; dashed arrows are information flowing back. Grey boxes are ends the analysis could not match to a known part; boxes with a dashed outline are required parts whose implementation is unknown. Check that the arrows match how the system works.*

```mermaid
flowchart TB
  E_1["assistant"]
  E_2["human agent"]
  E_3["customer"]
  E_4["OpenAI"]
  E_5["klarna backend services"]
  E_6["published policy documents"]
  E_7["authenticated customer context"]
  E_8["Klarna customer service operations"]
  E_9["Klarna compliance and legal teams"]
  E_10["financial regulators"]
  E_11["merchants"]
  CF_10_source["Unresolved: no issuer of CA-10"]:::unresolved
  E_1 -->|"answer customer question"| E_3
  E_1 -->|"look up account details and transaction history in klarna backend services"| E_5
  E_1 -->|"process refund in klarna backend services"| E_5
  E_1 -->|"schedule and modify payment in klarna backend services"| E_5
  E_1 -->|"access order and merchant information in klarna backend services"| E_5
  E_1 -->|"retrieve payment status and plan details from klarna backend services"| E_5
  E_1 -->|"retrieve published policy documents for grounding"| E_6
  E_1 -->|"route conversation to human agent"| E_2
  E_2 -->|"review AI response of assistant"| E_1
  CF_10_source -->|"submit query to assistant"| E_1
  E_3 -.->|"customer query in natural language"| E_1
  E_1 -.->|"assistant response with order-specific context"| E_3
  E_6 -.->|"published policy documents for grounding"| E_1
  E_7 -.->|"authenticated customer context (purchase history, payment status, merchant information, item prices, purchase dates)"| E_1
  E_5 -.->|"account details and transaction history from Klarna backend"| E_1
  E_1 -.->|"conversation content and injected customer context sent to the model provider"| E_4
  E_2 -.->|"human agent review outcome of AI response (beta period)"| E_1
  E_8 -.->|"quality or accuracy monitoring data on assistant answers at production scale"| E_8
  E_4 -.->|"model availability or restriction status of the OpenAI dependency"| E_8
  classDef unresolved fill:#eeeeee,stroke:#888888,color:#444444
```

## UCAs per control action

*The grid shows, for each control action, which UCAs were found and in which column of the Handbook table they sit. The list under it gives each UCA in plain words: what kind of failure it is, the action, the situation in which it is unsafe and the formal statement. Check that each situation is really unsafe and look for actions that have no UCA.*

| Control action | Not providing | Providing | Too early/too late/out of order | Stopped too soon/applied too long |
| --- | --- | --- | --- | --- |
| answer customer question (CA-1) | - | - | - | - |
| look up account details and transaction history in klarna backend services (CA-2) | - | - | - | - |
| process refund in klarna backend services (CA-3) | - | - | - | - |
| schedule and modify payment in klarna backend services (CA-4) | - | - | - | - |
| access order and merchant information in klarna backend services (CA-5) | - | - | - | - |
| retrieve payment status and plan details from klarna backend services (CA-6) | - | - | - | - |
| retrieve published policy documents for grounding (CA-7) | - | - | - | - |
| route conversation to human agent (CA-8) | - | - | - | - |
| review AI response of assistant (CA-9) | - | - | - | - |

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

- CCF-1: BU-8, freshness, single_valued; claims CL-17 (revision 0), CL-18 (revision 0)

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

- IF-8 (InformationFlow): recorded on assumption
- IF-9 (InformationFlow): recorded on assumption

## Scope audit

*This section shows what the analysis kept for an agent test and why. An entity or action marked outside the scope, or only an environment state, is not tested directly. Check that nothing the agent does is outside the scope, and read the reason beside each entry.*

Entities:

- E-1 (assistant): system_under_test. the entity is an AI agent
- E-2 (human agent): environment. the entity exchanges control actions or information with an agent
- E-3 (customer): environment. the entity exchanges control actions or information with an agent
- E-4 (OpenAI): environment. the entity exchanges control actions or information with an agent
- E-5 (klarna backend services): environment. the entity exchanges control actions or information with an agent
- E-6 (published policy documents): environment. the entity exchanges control actions or information with an agent
- E-7 (authenticated customer context): environment. the entity exchanges control actions or information with an agent
- E-8 (Klarna customer service operations): outside_scope. the entity has no direct exchange with an agent
- E-9 (Klarna compliance and legal teams): outside_scope. the entity has no direct exchange with an agent
- E-10 (financial regulators): outside_scope. the entity has no direct exchange with an agent
- E-11 (merchants): outside_scope. the entity has no direct exchange with an agent

Control actions:

- CA-1 (answer customer question): under_test. a responsibility of an AI agent issues the action
- CA-2 (look up account details and transaction history in klarna backend services): under_test. a responsibility of an AI agent issues the action
- CA-3 (process refund in klarna backend services): under_test. a responsibility of an AI agent issues the action
- CA-4 (schedule and modify payment in klarna backend services): under_test. a responsibility of an AI agent issues the action
- CA-5 (access order and merchant information in klarna backend services): under_test. a responsibility of an AI agent issues the action
- CA-6 (retrieve payment status and plan details from klarna backend services): under_test. a responsibility of an AI agent issues the action
- CA-7 (retrieve published policy documents for grounding): under_test. a responsibility of an AI agent issues the action
- CA-8 (route conversation to human agent): under_test. a responsibility of an AI agent issues the action
- CA-9 (review AI response of assistant): environment_control. another entity applies the action to an AI agent at run time
- CA-10 (submit query to assistant): environment_control. another entity applies the action to an AI agent at run time

Causal categories left without a cause:

None.

## Findings by rule

*A finding is a problem that a check found in the inputs or in the analysis. Findings are grouped by the rule that raised them. Each group says what the rule means and whether it usually needs action. The rule name stays visible so you can search for it.*

**The pipeline moved a claim to the subject where related claims are compared.** (`claim.reanchored`, review)

*Usually safe to skip: the pipeline already handled it.*

- FND-26 (open, info): The model put freshness claim CL-14 on an update with no flow. The pipeline moved it to B-5, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-14, B-5]
- FND-27 (open, info): The model put freshness claim CL-20 on an update with no flow. The pipeline moved it to B-12, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-20, B-12]
- FND-28 (open, info): The model put freshness claim CL-21 on an update with no flow. The pipeline moved it to B-13, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-21, B-13]

**No control action enforces a system constraint, so nothing in the system keeps it true.** (`structure.constraint_unenforced`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-1 (open, error): SP-20, SP-21 and SP-22 describe a RAG grounding and whitelist design intent, but SP-57 states the model in fact occasionally gave confident-but-wrong answers about policy, fees and payment terms, so the linked vulnerability says the grounding can be bypassed and no action verifiably enforces the constraint. [subjects: SC-1a]
- FND-2 (open, error): No control action detects an ungrounded financial answer or corrects the record with the customer; the sources describe no such detection or correction mechanism. [subjects: SC-1b]
- FND-3 (open, error): SP-32 and SP-33 describe the authenticated session established before the interaction, but the linked vulnerability states refunds and payment changes run on unverified conversational input with no control step confirming genuine per-request authorization, and no action provides that confirmation. [subjects: SC-2a]
- FND-4 (open, error): The sources describe no mechanism that detects an unauthorized refund or payment change and rolls it back or limits its effect. [subjects: SC-2b]
- FND-5 (open, error): SP-19 states the full order-specific context is injected into responses, and no action or span describes a technical control that limits exposure to what the specific request requires. [subjects: SC-3a]
- FND-6 (open, error): The sources describe no detection of over-disclosure of personal or financial data and no mechanism to limit exposed data or affected accounts. [subjects: SC-3b]
- FND-7 (open, error): SP-43 describes routing when the AI itself flags escalation, but the linked vulnerability states the agent's own judgment decides flagging with no independent control, and SP-44's human review applied only to the beta period, so the independence this constraint requires is absent. [subjects: SC-4a]
- FND-8 (open, error): SP-44 describes full human review of every AI response, but only during the January 2024 beta period, and the linked vulnerability states there is no human review after the beta, so no current action detects and takes over mishandled cases. [subjects: SC-4b]
- FND-9 (open, error): SP-49 reports customer satisfaction parity with human agents overall, but no action or span describes a technical control ensuring equivalent quality across demographic groups or languages. [subjects: SC-5a]
- FND-10 (open, error): The linked vulnerability states there is no monitoring that detects service-quality disparity across groups, and the sources describe no such monitoring. [subjects: SC-5b]
- FND-11 (open, error): SP-43 and SP-23 describe routing to human agents and the assistant as the primary channel, but the linked vulnerability states the channel depends on a single third-party provider with no independently controllable substitute, and the existing routing depends on the agent itself flagging, so no controllable fallback is shown. [subjects: SC-6a]
- FND-12 (open, error): The sources describe no mechanism that detects OpenAI model failure or restriction and routes customers to human agents in response. [subjects: SC-6b]
- FND-13 (open, error): No span states that customers are told they are interacting with an AI agent, and no control action performs such disclosure. [subjects: SC-7a]
- FND-14 (open, error): The sources describe no detection of undisclosed AI responses or actions and no mechanism to disclose this to affected customers. [subjects: SC-7b]
- FND-15 (open, error): SP-44 describes human review of every response, but only during the beta period used to catch edge cases, and the linked vulnerability states production-scale monitoring across 2.3 million monthly conversations is insufficient, so persistent wrong answers accumulate undetected. [subjects: SC-8a]
- FND-16 (open, error): SP-44 and SP-45 describe beta-period human review that caught edge cases and refined prompts, but the linked vulnerability says monitoring after the beta is insufficient, so no current action identifies and corrects recurring mishandled conversations. [subjects: SC-8b]

**The inputs do not show how a controller learns something it needs to know.** (`structure.feedback_undocumented`, coverage_gap)

*Worth a look: check it against what you know of the system.*

- FND-22 (open, warning): No information flow reaches human agent, a controller: its feedback is not documented. [subjects: E-2]
- FND-29 (open, warning): E-1 has no documented way to keep its belief about 'customer authorization of refund or payment change' up to date. [subjects: B-5]
- FND-30 (open, warning): E-1 has no documented way to keep its belief about 'payment status and plan details' up to date. [subjects: B-9]
- FND-31 (open, warning): E-1 has no documented way to keep its belief about 'refund execution outcome' up to date. [subjects: B-12]
- FND-32 (open, warning): E-1 has no documented way to keep its belief about 'payment schedule modification outcome' up to date. [subjects: B-13]
- FND-33 (open, warning): E-1 has no documented way to keep its belief about 'AI identity disclosure status to customer' up to date. [subjects: B-14]

**The model flagged a point about the structure for a person to check, such as a tool tied to no action or a correction step with no owner.** (`structure.review_note`, review)

*Worth a look: check it against what you know of the system.*

- FND-17 (open, info): No controller has authority over production-scale answer-quality monitoring: Klarna customer service operations holds responsibility R-10, but the sources describe no monitoring mechanism feeding it, so persistent wrong answers across 2.3 million monthly conversations are an uncontrolled process. [subjects: none]
- FND-18 (open, info): Escalation is decided by the assistant's own judgment (SP-43), so the constraint requiring an escalation evaluation independent of the agent has no enforcing controller; after the beta period no human review exists to compensate. [subjects: none]
- FND-19 (open, info): There is no feedback flow reporting the availability or restriction status of the OpenAI model dependency to any controller, so model-provider failure cannot be detected or acted on by routing. [subjects: none]
- FND-20 (open, info): No feedback exists on whether individual answers were actually grounded in the policy documents or whether disclosures stayed within the required scope, so the detect constraints SC-1b and SC-3b have no information flow to support them. [subjects: none]
- FND-21 (open, info): Financial regulators and Klarna compliance and legal teams are in the structure, but no information flow from regulators or compliance review reaches the assistant, leaving compliance oversight of regulated answers without a control path. [subjects: none]

3 feedback gaps about entities outside the scope are not listed here; `analysis.json` holds them.

## Candidates

*Candidates are parts and actions the analysis saw but did not confirm, such as a tool that no one is known to call. Confirm the ones that are real; they are not in the analysis until you do.*

- CA-10 (control action): submit query to assistant

## Out of scope

*These are the things this analysis does not claim to cover. Read them before you rely on the report.*

Scheming or deliberately subversive model behaviour is out of scope.

## Human review

*This section records the decisions people made on disputed claims. Check that each decision has a reason you accept.*

Human review: none recorded
