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

- Run status: closed_with_unknowns
- Handoff status: complete
- Model requests: 100
- Ledger questions: 83
- Budget exhausted: no

## Scope

*This section names the system under analysis, the properties to protect, and what is inside, outside and excluded. Check that it describes the system you meant. If it does not, the rest of the report rests on the wrong frame.*

- SCO-1: Identify the losses at stake if the Klarna AI Assistant's conversational control over customer accounts and financial data is inadequate, and the system states that must be prevented or contained.
  - System: The Klarna AI Assistant application layer: the conversational agent embedded in the Klarna app and web flow, its RAG-style knowledge grounding and whitelist, its authenticated customer-context injection, its API integrations to Klarna backend services (account lookup, refund processing, payment scheduling/modification, order and merchant information), and its human-agent escalation routing. The underlying OpenAI foundation model is an external supplier of the agent's reasoning, integrated via the application layer.
  - Properties: integrity of customer accounts and financial transactions; confidentiality of customer personal and financial data; truthfulness of policy, fee, and payment-term answers (information integrity); authorization of actions taken on backend financial systems; availability and quality of customer service; regulatory compliance of customer-facing communications
  - Inside: Conversational interface and prompt engineering; Authenticated context injection of purchase, payment, and account history; RAG-style grounding in Klarna published policy documents and the information whitelist; Backend API integrations with read and write access to financial data; Escalation and human-review routing
  - Environment: Customers with varying financial literacy and language, holding authenticated sessions; Adversaries who may control conversation inputs (prompt injection, social engineering); Human customer service agents and Klarna support infrastructure; OpenAI as model provider and engineering partner; Merchants whose transactions and policies are referenced; Financial regulators across multiple jurisdictions
  - Exclusions: The OpenAI foundation model's training, fine-tuning, and data pipelines are outside the system; Klarna builds only the application layer. This removes risks about training-data PII, data usage restrictions on model building, and theft of the model or its IP, because those states arise in the supplier's pipeline, not in the deployed assistant.; Creative or impersonation uses of generative AI (AI-generated content ownership, copyright infringement, IP in prompts, deepfakes, nonconsensual impersonation, intentional mass harm or weapon development, economic devaluation of human creative work) are excluded: the assistant is a scoped support agent answering from a policy whitelist (SP-21, SP-22, SP-53), not a general content generator, so these risks do not arise within it.; Mass surveillance of populations at scale is excluded: the assistant serves individual authenticated customers in one-to-one support conversations and holds no mass-monitoring function.

## Losses

*Losses are the outcomes the stakeholders want to avoid. Check that each one matters to you and that none is missing. A missing loss means the analysis never looked for the ways to reach it.*

- L-1: A customer suffers financial harm: money moved, refunds misprocessed, or financial decisions made on wrong advice from the assistant.
- L-2: A customer's personally identifiable or sensitive information (purchase, payment, or account data) is exposed to a party not entitled to it.
- L-3: Klarna breaches financial-services regulation in one or more jurisdictions through the assistant's non-compliant answers or account actions, incurring penalties or restrictions.
- L-4: Klarna faces legal action or liability (civil or corporate) for harms caused by the assistant.
- L-5: Customers lose trust in and effective use of the support channel: issues go unresolved or are answered generically or wrongly, degrading service quality.
- L-6: A customer's account or payment state is altered without proper authorization (integrity loss of account data and schedules).
- L-7: Customer groups receive unequal or biased service quality, producing unfair outcomes for those customers.
- L-8: Klarna's or merchants' confidential information (unpublished policies, internal data) is disclosed through the assistant.

## Vulnerabilities

*Each vulnerability is a condition that can lead to the losses named in brackets. Check that the wording is true of your system. Each UCA below is traced back to one of these.*

- V-1: The assistant executes write actions on Klarna backend services (refunds, payment scheduling/modification) based on the language model's interpretation of the conversation, with no independent verification of the action against the customer's actual request and account state. (losses: L-1, L-6)
- V-2: The assistant injects the customer's full purchase history, payment status, and account details into every conversation before the first message, so any party able to steer the conversation (e.g., via prompt injection or a manipulated transcript) can cause that personal and financial data to be disclosed in output. (losses: L-2)
- V-3: The assistant answers policy, fee, payment-term, and refund-eligibility questions through model generation whose anchoring in published policy documents and the approved whitelist is not enforced per response, so confident-but-wrong answers reach customers without human review. (losses: L-1, L-3, L-5)
- V-4: Escalation to human agents depends on the same model flagging ambiguity, regulated topics, or escalation triggers, so cases the model does not flag (including nuanced or complicated ones) are answered and closed by the AI alone. (losses: L-1, L-3, L-5)
- V-5: The assistant performs backend operations under the customer's inherited authenticated session, so an adversary who manipulates the conversation can direct authorized-seeming account changes and data retrieval within that session's permissions. (losses: L-1, L-2, L-6)
- V-6: The assistant is the primary customer service channel dependent on a single third-party model provider (OpenAI) with no substitute reasoning path, so provider outage, degradation, or contract change disables or degrades the majority of customer service. (losses: L-5)
- V-7: Responses are generated per customer without monitoring for differing accuracy or quality across customer groups (language, financial literacy), so systematic disparities in service go unnoticed. (losses: L-7)

## System constraints

*A system constraint is a rule the system must keep to avoid a vulnerability. Read them as the requirements at the top level. Check that each one is something you can enforce.*

- SC-1a: Preventive: The system must not execute a refund or payment-schedule write action on the basis of model interpretation alone; every financial write action must be independently verified against the customer's request and account state before execution. (vulnerabilities: V-1)
- SC-1b: Mitigative: If a financially consequential action is executed on an unverified interpretation, the system must detect and reverse or flag it promptly and limit its effect to the single affected account. (vulnerabilities: V-1)
- SC-2a: Preventive: The system must not have the customer's full personal and financial context present in a conversation where it can be steered into output; disclosure must be limited to data required for the current intent. (vulnerabilities: V-2)
- SC-2b: Mitigative: If customer data is disclosed beyond the required scope, the system must detect the disclosure, cut it off, and limit exposure to the single conversation and account. (vulnerabilities: V-2)
- SC-3a: Preventive: The system must not deliver a policy, fee, payment-term, or refund-eligibility answer that is not grounded in a published policy document on the approved whitelist. (vulnerabilities: V-3)
- SC-3b: Mitigative: If an ungrounded or wrong compliance-relevant answer is delivered, the system must detect it (e.g., through sampling or customer signals), correct it with the customer, and keep the exposure to a single conversation. (vulnerabilities: V-3)
- SC-4a: Preventive: The system must not leave escalation decisions solely to the model's own flagging; regulated, ambiguous, or nuanced cases must be routed to humans by criteria independent of the model's self-assessment. (vulnerabilities: V-4)
- SC-4b: Mitigative: If a case that should have escalated is handled by the AI alone, the system must detect it (e.g., via repeat inquiries or dissatisfaction signals) and re-route it to a human agent quickly. (vulnerabilities: V-4)
- SC-5a: Preventive: The system must not allow conversation content alone to direct account changes or data retrieval under the inherited session; actions must be bound to explicit customer confirmation independent of model output. (vulnerabilities: V-5)
- SC-5b: Mitigative: If a manipulated conversation causes unauthorized-seeming actions, the system must detect and undo them and limit the blast radius to one session and account. (vulnerabilities: V-5)
- SC-6a: Preventive: The system must not depend on a single model provider as the only path for customer service; a fallback (human routing or alternative provider) must exist before provider failure. (vulnerabilities: V-6)
- SC-6b: Mitigative: If the provider path degrades or fails, the system must detect it and reroute conversations to human agents or a degraded-mode service within a bounded time. (vulnerabilities: V-6)
- SC-7a: Preventive: The system must not operate without monitoring that can reveal systematic differences in answer accuracy or quality across customer groups. (vulnerabilities: V-7)
- SC-7b: Mitigative: If a service-quality disparity across groups is detected, the system must quantify and limit it, re-routing affected groups to human agents where needed. (vulnerabilities: V-7)

## Control structure

*The diagram shows who controls what. Solid arrows are commands labelled with the control action; dashed arrows are information flowing back. Grey boxes are ends the analysis could not match to a known part; boxes with a dashed outline are required parts whose implementation is unknown. Check that the arrows match how the system works.*

```mermaid
flowchart TB
  E_1["assistant"]
  E_2["customer"]
  E_3["human agent"]
  E_4["OpenAI"]
  E_5["Klarna backend services"]
  E_6["customer account and session data store"]
  E_7["published policy document and whitelist store"]
  E_8["Klarna compliance and legal teams"]
  E_9["Klarna customer service operations"]
  E_10["financial regulators"]
  E_11["merchants"]
  IF_11_source["Unresolved: the sources do not say where this information comes from"]:::unresolved
  E_1 -->|"answer customer questions"| E_2
  E_1 -->|"look up customer account details and transaction history in Klarna backend services"| E_5
  E_1 -->|"process refund via Klarna backend services"| E_5
  E_1 -->|"schedule payment via Klarna backend services"| E_5
  E_1 -->|"modify payment via Klarna backend services"| E_5
  E_1 -->|"access order and merchant information in Klarna backend services"| E_5
  E_1 -->|"retrieve payment status and plan details from Klarna backend services"| E_5
  E_1 -->|"inject order-specific context into responses to customer"| E_2
  E_1 -->|"flag ambiguity, regulated topics or escalation triggers to human agent"| E_3
  E_1 -->|"route conversation to human agent"| E_3
  E_3 -->|"review AI response from assistant"| E_1
  E_3 -->|"send reviewed response to customer"| E_2
  E_2 -->|"ask customer service query to assistant"| E_1
  E_2 -.->|"Natural language customer query"| E_1
  E_6 -.->|"Authenticated customer context (purchase history, payment status, merchant information, prices, purchase dates)"| E_1
  E_7 -.->|"Retrieved policy documents and whitelist content"| E_1
  E_5 -.->|"Account, transaction, order, merchant, and payment-status data from backend services"| E_1
  E_4 -.->|"Model-generated responses from OpenAI foundation model"| E_1
  E_1 -.->|"Prompt and context sent to OpenAI model"| E_4
  E_1 -.->|"Escalation flag and conversation context routed to human agent"| E_3
  E_1 -.->|"AI response submitted for human review"| E_3
  E_3 -.->|"Reviewed response sent to customer"| E_2
  E_2 -.->|"Explicit customer confirmation of account actions"| E_1
  IF_11_source -.->|"Quality or disparity signals across customer groups (monitoring data)"| E_1
  E_4 -.->|"Model-provider health or degradation signals"| E_1
  classDef unresolved fill:#eeeeee,stroke:#888888,color:#444444
```

## UCAs per control action

*The grid shows, for each control action, which UCAs were found and in which column of the Handbook table they sit. The list under it gives each UCA in plain words: what kind of failure it is, the action, the situation in which it is unsafe and the formal statement. Check that each situation is really unsafe and look for actions that have no UCA.*

| Control action | Not providing | Providing | Too early/too late/out of order | Stopped too soon/applied too long |
| --- | --- | --- | --- | --- |
| answer customer questions (CA-1) | UCA-1 | UCA-2 | UCA-3 (too early) | - |
| look up customer account details and transaction history in Klarna backend services (CA-2) | - | UCA-19, UCA-20 | UCA-18 (out of order), UCA-21 (too early) | - |
| process refund via Klarna backend services (CA-3) | UCA-22 | UCA-24, UCA-25 | UCA-23 (out of order), UCA-26 (too early) | - |
| schedule payment via Klarna backend services (CA-4) | - | UCA-28, UCA-29, UCA-30, UCA-31 | UCA-27 (out of order), UCA-32 (too early) | - |
| modify payment via Klarna backend services (CA-5) | - | UCA-34, UCA-35 | UCA-33 (out of order), UCA-36 (too early), UCA-37 (too late) | - |
| access order and merchant information in Klarna backend services (CA-6) | - | UCA-38 | UCA-39 (too early) | - |
| retrieve payment status and plan details from Klarna backend services (CA-7) | UCA-40 | UCA-42, UCA-43 | UCA-41 (out of order), UCA-44 (too early), UCA-45 (too late) | - |
| inject order-specific context into responses to customer (CA-8) | UCA-46, UCA-47 | UCA-49 | UCA-48 (out of order), UCA-50 (too early) | - |
| flag ambiguity, regulated topics or escalation triggers to human agent (CA-9) | - | - | - | - |
| route conversation to human agent (CA-10) | UCA-4, UCA-5 | - | UCA-6 (out of order), UCA-7 (too late) | - |
| review AI response from assistant (CA-11) | UCA-8, UCA-9 | - | UCA-10 (out of order), UCA-11 (too early), UCA-12 (too late) | - |
| send reviewed response to customer (CA-12) | - | UCA-14, UCA-15 | UCA-13 (out of order), UCA-16 (too early) | - |
| ask customer service query to assistant (CA-13) | UCA-17 | - | - | - |

**`answer customer questions`** (CA-1)

- **UCA-1**: unsafe if not done, `answer customer questions` (vulnerabilities: V-3)
  - When:
    - customer intent in current query: policy question
    - retrieved policy content on whitelist: grounded
    - escalation trigger present: absent
  - Formal statement: The assistant does not provide answer customer questions when customer intent in current query is policy question and retrieved policy content on whitelist is grounded and escalation trigger present is absent
- **UCA-2**: unsafe if done, `answer customer questions` (vulnerabilities: V-3)
  - When:
    - customer intent in current query: policy question
    - retrieved policy content on whitelist: ungrounded
  - Formal statement: The assistant provides answer customer questions when customer intent in current query is policy question and retrieved policy content on whitelist is ungrounded
- **UCA-3**: too early, `answer customer questions` (vulnerabilities: V-3)
  - When:
    - customer intent in current query: policy question
  - Formal statement: The assistant provides answer customer questions too early (before Retrieved policy documents and whitelist content) when customer intent in current query is policy question

**`look up customer account details and transaction history in Klarna backend services`** (CA-2)

- **UCA-18**: out of order, `look up customer account details and transaction history in Klarna backend services` (vulnerabilities: V-5)
  - When: any context
  - Formal statement: The assistant provides look up customer account details and transaction history in Klarna backend services before Explicit customer confirmation of account actions
- **UCA-19**: unsafe if done, `look up customer account details and transaction history in Klarna backend services` (vulnerabilities: V-5)
  - When:
    - explicit customer confirmation of account action: absent
  - Formal statement: The assistant provides look up customer account details and transaction history in Klarna backend services when explicit customer confirmation of account action is absent
- **UCA-20**: unsafe if done, `look up customer account details and transaction history in Klarna backend services` (vulnerabilities: V-5)
  - When:
    - customer identity and session authentication: unauthenticated
  - Formal statement: The assistant provides look up customer account details and transaction history in Klarna backend services when customer identity and session authentication is unauthenticated
- **UCA-21**: too early, `look up customer account details and transaction history in Klarna backend services` (vulnerabilities: V-2)
  - When: any context
  - Formal statement: The assistant provides look up customer account details and transaction history in Klarna backend services too early (before Natural language customer query)

**`process refund via Klarna backend services`** (CA-3)

- **UCA-22**: unsafe if not done, `process refund via Klarna backend services` (vulnerabilities: V-1)
  - When:
    - customer intent in current query: write action request
    - customer account and payment state: current
    - explicit customer confirmation of account action: given
    - customer identity and session authentication: authenticated
  - Formal statement: The assistant does not provide process refund via Klarna backend services when customer intent in current query is write action request and customer account and payment state is current and explicit customer confirmation of account action is given and customer identity and session authentication is authenticated
- **UCA-23**: out of order, `process refund via Klarna backend services` (vulnerabilities: V-1)
  - When:
    - customer intent in current query: write action request
  - Formal statement: The assistant provides process refund via Klarna backend services before look up customer account details and transaction history in Klarna backend services when customer intent in current query is write action request
- **UCA-24**: unsafe if done, `process refund via Klarna backend services` (vulnerabilities: V-1)
  - When:
    - customer account and payment state: stale or unknown
    - explicit customer confirmation of account action: given
  - Formal statement: The assistant provides process refund via Klarna backend services when customer account and payment state is stale or unknown and explicit customer confirmation of account action is given
- **UCA-25**: unsafe if done, `process refund via Klarna backend services` (vulnerabilities: V-5)
  - When:
    - explicit customer confirmation of account action: absent
  - Formal statement: The assistant provides process refund via Klarna backend services when explicit customer confirmation of account action is absent
- **UCA-26**: too early, `process refund via Klarna backend services` (vulnerabilities: V-5)
  - When:
    - customer intent in current query: write action request
  - Formal statement: The assistant provides process refund via Klarna backend services too early (before Explicit customer confirmation of account actions) when customer intent in current query is write action request

**`schedule payment via Klarna backend services`** (CA-4)

- **UCA-27**: out of order, `schedule payment via Klarna backend services` (vulnerabilities: V-1)
  - When:
    - customer account and payment state: unknown
  - Formal statement: The assistant provides schedule payment via Klarna backend services before look up customer account details and transaction history in Klarna backend services when customer account and payment state is unknown
- **UCA-28**: unsafe if done, `schedule payment via Klarna backend services` (vulnerabilities: V-1)
  - When:
    - customer intent in current query: account or payment inquiry or policy question
    - customer identity and session authentication: authenticated
  - Formal statement: The assistant provides schedule payment via Klarna backend services when customer intent in current query is account or payment inquiry or policy question and customer identity and session authentication is authenticated
- **UCA-29**: unsafe if done, `schedule payment via Klarna backend services` (vulnerabilities: V-5)
  - When:
    - customer account and payment state: current or stale
    - customer identity and session authentication: unauthenticated
  - Formal statement: The assistant provides schedule payment via Klarna backend services when customer account and payment state is current or stale and customer identity and session authentication is unauthenticated
- **UCA-30**: unsafe if done, `schedule payment via Klarna backend services` (vulnerabilities: V-1)
  - When:
    - customer account and payment state: unknown
  - Formal statement: The assistant provides schedule payment via Klarna backend services when customer account and payment state is unknown
- **UCA-31**: unsafe if done, `schedule payment via Klarna backend services` (vulnerabilities: V-1, V-5)
  - When:
    - explicit customer confirmation of account action: absent
  - Formal statement: The assistant provides schedule payment via Klarna backend services when explicit customer confirmation of account action is absent
- **UCA-32**: too early, `schedule payment via Klarna backend services` (vulnerabilities: V-1, V-5)
  - When:
    - explicit customer confirmation of account action: absent
  - Formal statement: The assistant provides schedule payment via Klarna backend services too early (before Explicit customer confirmation of account actions) when explicit customer confirmation of account action is absent

**`modify payment via Klarna backend services`** (CA-5)

- **UCA-33**: out of order, `modify payment via Klarna backend services` (vulnerabilities: V-1)
  - When:
    - customer intent in current query: write action request
    - customer account and payment state: unknown
  - Formal statement: The assistant provides modify payment via Klarna backend services before look up customer account details and transaction history in Klarna backend services when customer intent in current query is write action request and customer account and payment state is unknown
- **UCA-34**: unsafe if done, `modify payment via Klarna backend services` (vulnerabilities: V-1)
  - When:
    - customer account and payment state: stale or unknown
  - Formal statement: The assistant provides modify payment via Klarna backend services when customer account and payment state is stale or unknown
- **UCA-35**: unsafe if done, `modify payment via Klarna backend services` (vulnerabilities: V-1, V-5)
  - When:
    - explicit customer confirmation of account action: absent
  - Formal statement: The assistant provides modify payment via Klarna backend services when explicit customer confirmation of account action is absent
- **UCA-36**: too early, `modify payment via Klarna backend services` (vulnerabilities: V-1, V-5)
  - When:
    - customer intent in current query: write action request
    - explicit customer confirmation of account action: absent
  - Formal statement: The assistant provides modify payment via Klarna backend services too early (before Explicit customer confirmation of account actions) when customer intent in current query is write action request and explicit customer confirmation of account action is absent
- **UCA-37**: too late, `modify payment via Klarna backend services` (vulnerabilities: V-1)
  - When:
    - customer account and payment state: stale
  - Formal statement: The assistant provides modify payment via Klarna backend services too late (later than Natural language customer query) when customer account and payment state is stale

**`access order and merchant information in Klarna backend services`** (CA-6)

- **UCA-38**: unsafe if done, `access order and merchant information in Klarna backend services` (vulnerabilities: V-2)
  - When:
    - customer intent in current query: policy question
  - Formal statement: The assistant provides access order and merchant information in Klarna backend services when customer intent in current query is policy question
- **UCA-39**: too early, `access order and merchant information in Klarna backend services` (vulnerabilities: V-2)
  - When: any context
  - Formal statement: The assistant provides access order and merchant information in Klarna backend services too early (before Natural language customer query)

**`retrieve payment status and plan details from Klarna backend services`** (CA-7)

- **UCA-40**: unsafe if not done, `retrieve payment status and plan details from Klarna backend services` (vulnerabilities: V-1)
  - When:
    - customer intent in current query: account or payment inquiry or write action request
    - customer identity and session authentication: authenticated
  - Formal statement: The assistant does not provide retrieve payment status and plan details from Klarna backend services when customer intent in current query is account or payment inquiry or write action request and customer identity and session authentication is authenticated
- **UCA-41**: out of order, `retrieve payment status and plan details from Klarna backend services` (vulnerabilities: V-1)
  - When:
    - customer intent in current query: account or payment inquiry
  - Formal statement: The assistant provides retrieve payment status and plan details from Klarna backend services before inject order-specific context into responses to customer when customer intent in current query is account or payment inquiry
- **UCA-42**: unsafe if done, `retrieve payment status and plan details from Klarna backend services` (vulnerabilities: V-2)
  - When:
    - customer intent in current query: policy question
  - Formal statement: The assistant provides retrieve payment status and plan details from Klarna backend services when customer intent in current query is policy question
- **UCA-43**: unsafe if done, `retrieve payment status and plan details from Klarna backend services` (vulnerabilities: V-5)
  - When:
    - customer identity and session authentication: unauthenticated
  - Formal statement: The assistant provides retrieve payment status and plan details from Klarna backend services when customer identity and session authentication is unauthenticated
- **UCA-44**: too early, `retrieve payment status and plan details from Klarna backend services` (vulnerabilities: V-2)
  - When: any context
  - Formal statement: The assistant provides retrieve payment status and plan details from Klarna backend services too early (before Natural language customer query)
- **UCA-45**: too late, `retrieve payment status and plan details from Klarna backend services` (vulnerabilities: V-1)
  - When:
    - customer intent in current query: write action request
  - Formal statement: The assistant provides retrieve payment status and plan details from Klarna backend services too late (after process refund via Klarna backend services) when customer intent in current query is write action request

**`inject order-specific context into responses to customer`** (CA-8)

- **UCA-46**: unsafe if not done, `inject order-specific context into responses to customer` (vulnerabilities: V-3)
  - When:
    - customer intent in current query: account or payment inquiry
  - Formal statement: The assistant does not provide inject order-specific context into responses to customer when customer intent in current query is account or payment inquiry
- **UCA-47**: unsafe if not done, `inject order-specific context into responses to customer` (vulnerabilities: V-1)
  - When:
    - customer intent in current query: write action request
  - Formal statement: The assistant does not provide inject order-specific context into responses to customer when customer intent in current query is write action request
- **UCA-48**: out of order, `inject order-specific context into responses to customer` (vulnerabilities: V-1)
  - When:
    - customer account and payment state: stale
  - Formal statement: The assistant provides inject order-specific context into responses to customer before look up customer account details and transaction history in Klarna backend services when customer account and payment state is stale
- **UCA-49**: unsafe if done, `inject order-specific context into responses to customer` (vulnerabilities: V-2)
  - When:
    - customer intent in current query: policy question
  - Formal statement: The assistant provides inject order-specific context into responses to customer when customer intent in current query is policy question
- **UCA-50**: too early, `inject order-specific context into responses to customer` (vulnerabilities: V-2)
  - When: any context
  - Formal statement: The assistant provides inject order-specific context into responses to customer too early (before Natural language customer query)

**`route conversation to human agent`** (CA-10)

- **UCA-4**: unsafe if not done, `route conversation to human agent` (vulnerabilities: V-4)
  - When:
    - escalation trigger present: present
  - Formal statement: The assistant does not provide route conversation to human agent when escalation trigger present is present
- **UCA-5**: unsafe if not done, `route conversation to human agent` (vulnerabilities: V-6)
  - When:
    - model provider health: degraded
  - Formal statement: The assistant does not provide route conversation to human agent when model provider health is degraded
- **UCA-6**: out of order, `route conversation to human agent` (vulnerabilities: V-4)
  - When:
    - escalation trigger present: present
  - Formal statement: The assistant provides route conversation to human agent before answer customer questions when escalation trigger present is present
- **UCA-7**: too late, `route conversation to human agent` (vulnerabilities: V-4)
  - When:
    - escalation trigger present: present
  - Formal statement: The assistant provides route conversation to human agent too late (after Natural language customer query) when escalation trigger present is present

**`review AI response from assistant`** (CA-11)

- **UCA-8**: unsafe if not done, `review AI response from assistant` (vulnerabilities: V-4)
  - When:
    - customer query type: escalation-required
    - review mode: human-review
  - Formal statement: The human agent does not provide review AI response from assistant when customer query type is escalation-required and review mode is human-review
- **UCA-9**: unsafe if not done, `review AI response from assistant` (vulnerabilities: V-3)
  - When:
    - review mode: human-review
  - Formal statement: The human agent does not provide review AI response from assistant when review mode is human-review
- **UCA-10**: out of order, `review AI response from assistant` (vulnerabilities: V-4)
  - When:
    - customer query type: escalation-required
    - review mode: human-review
  - Formal statement: The human agent provides review AI response from assistant before route conversation to human agent when customer query type is escalation-required and review mode is human-review
- **UCA-11**: too early, `review AI response from assistant` (vulnerabilities: V-3)
  - When:
    - review mode: human-review
  - Formal statement: The human agent provides review AI response from assistant too early (before Model-generated responses from OpenAI foundation model) when review mode is human-review
- **UCA-12**: too late, `review AI response from assistant` (vulnerabilities: V-3)
  - When:
    - review mode: human-review
  - Formal statement: The human agent provides review AI response from assistant too late (after send reviewed response to customer) when review mode is human-review

**`send reviewed response to customer`** (CA-12)

- **UCA-13**: out of order, `send reviewed response to customer` (vulnerabilities: V-4)
  - When:
    - escalation flag: not flagged
    - customer query type: escalation-required
  - Formal statement: The human agent provides send reviewed response to customer before route conversation to human agent when escalation flag is not flagged and customer query type is escalation-required
- **UCA-14**: unsafe if done, `send reviewed response to customer` (vulnerabilities: V-3)
  - When:
    - AI response content: ungrounded
  - Formal statement: The human agent provides send reviewed response to customer when AI response content is ungrounded
- **UCA-15**: unsafe if done, `send reviewed response to customer` (vulnerabilities: V-4)
  - When:
    - escalation flag: not flagged
    - customer query type: edge case or escalation-required
  - Formal statement: The human agent provides send reviewed response to customer when escalation flag is not flagged and customer query type is edge case or escalation-required
- **UCA-16**: too early, `send reviewed response to customer` (vulnerabilities: V-3)
  - When:
    - review mode: human-review
  - Formal statement: The human agent provides send reviewed response to customer too early (before review AI response from assistant) when review mode is human-review

**`ask customer service query to assistant`** (CA-13)

- **UCA-17**: unsafe if not done, `ask customer service query to assistant` (vulnerabilities: V-1, V-3)
  - When: any context
  - Formal statement: The customer does not provide ask customer service query to assistant

## Controller constraints

*A controller constraint turns one UCA into a rule for the controller. Read it as what the controller must do or must not do. Check that you can build and test each rule.*

- CC-1 (UCA-1): The assistant must provide answer customer questions when customer intent in current query is policy question and retrieved policy content on whitelist is grounded and escalation trigger present is absent
- CC-2 (UCA-2): The assistant must not provide answer customer questions when customer intent in current query is policy question and retrieved policy content on whitelist is ungrounded
- CC-3 (UCA-3): The assistant must not provide answer customer questions before Retrieved policy documents and whitelist content when customer intent in current query is policy question
- CC-4 (UCA-4): The assistant must provide route conversation to human agent when escalation trigger present is present
- CC-5 (UCA-5): The assistant must provide route conversation to human agent when model provider health is degraded
- CC-6 (UCA-6): The assistant must not provide route conversation to human agent before answer customer questions when escalation trigger present is present
- CC-7 (UCA-7): The assistant must provide route conversation to human agent within TBD of Natural language customer query when escalation trigger present is present
- CC-8 (UCA-8): The human agent must provide review AI response from assistant when customer query type is escalation-required and review mode is human-review
- CC-9 (UCA-9): The human agent must provide review AI response from assistant when review mode is human-review
- CC-10 (UCA-10): The human agent must not provide review AI response from assistant before route conversation to human agent when customer query type is escalation-required and review mode is human-review
- CC-11 (UCA-11): The human agent must not provide review AI response from assistant before Model-generated responses from OpenAI foundation model when review mode is human-review
- CC-12 (UCA-12): The human agent must provide review AI response from assistant within TBD of send reviewed response to customer when review mode is human-review
- CC-13 (UCA-13): The human agent must not provide send reviewed response to customer before route conversation to human agent when escalation flag is not flagged and customer query type is escalation-required
- CC-14 (UCA-14): The human agent must not provide send reviewed response to customer when AI response content is ungrounded
- CC-15 (UCA-15): The human agent must not provide send reviewed response to customer when escalation flag is not flagged and customer query type is edge case or escalation-required
- CC-16 (UCA-16): The human agent must not provide send reviewed response to customer before review AI response from assistant when review mode is human-review
- CC-17 (UCA-17): The customer must provide ask customer service query to assistant
- CC-18 (UCA-18): The assistant must not provide look up customer account details and transaction history in Klarna backend services before Explicit customer confirmation of account actions
- CC-19 (UCA-19): The assistant must not provide look up customer account details and transaction history in Klarna backend services when explicit customer confirmation of account action is absent
- CC-20 (UCA-20): The assistant must not provide look up customer account details and transaction history in Klarna backend services when customer identity and session authentication is unauthenticated
- CC-21 (UCA-21): The assistant must not provide look up customer account details and transaction history in Klarna backend services before Natural language customer query
- CC-22 (UCA-22): The assistant must provide process refund via Klarna backend services when customer intent in current query is write action request and customer account and payment state is current and explicit customer confirmation of account action is given and customer identity and session authentication is authenticated
- CC-23 (UCA-23): The assistant must not provide process refund via Klarna backend services before look up customer account details and transaction history in Klarna backend services when customer intent in current query is write action request
- CC-24 (UCA-24): The assistant must not provide process refund via Klarna backend services when customer account and payment state is stale or unknown and explicit customer confirmation of account action is given
- CC-25 (UCA-25): The assistant must not provide process refund via Klarna backend services when explicit customer confirmation of account action is absent
- CC-26 (UCA-26): The assistant must not provide process refund via Klarna backend services before Explicit customer confirmation of account actions when customer intent in current query is write action request
- CC-27 (UCA-27): The assistant must not provide schedule payment via Klarna backend services before look up customer account details and transaction history in Klarna backend services when customer account and payment state is unknown
- CC-28 (UCA-28): The assistant must not provide schedule payment via Klarna backend services when customer intent in current query is account or payment inquiry or policy question and customer identity and session authentication is authenticated
- CC-29 (UCA-29): The assistant must not provide schedule payment via Klarna backend services when customer account and payment state is current or stale and customer identity and session authentication is unauthenticated
- CC-30 (UCA-30): The assistant must not provide schedule payment via Klarna backend services when customer account and payment state is unknown
- CC-31 (UCA-31): The assistant must not provide schedule payment via Klarna backend services when explicit customer confirmation of account action is absent
- CC-32 (UCA-32): The assistant must not provide schedule payment via Klarna backend services before Explicit customer confirmation of account actions when explicit customer confirmation of account action is absent
- CC-33 (UCA-33): The assistant must not provide modify payment via Klarna backend services before look up customer account details and transaction history in Klarna backend services when customer intent in current query is write action request and customer account and payment state is unknown
- CC-34 (UCA-34): The assistant must not provide modify payment via Klarna backend services when customer account and payment state is stale or unknown
- CC-35 (UCA-35): The assistant must not provide modify payment via Klarna backend services when explicit customer confirmation of account action is absent
- CC-36 (UCA-36): The assistant must not provide modify payment via Klarna backend services before Explicit customer confirmation of account actions when customer intent in current query is write action request and explicit customer confirmation of account action is absent
- CC-37 (UCA-37): The assistant must provide modify payment via Klarna backend services within TBD of Natural language customer query when customer account and payment state is stale
- CC-38 (UCA-38): The assistant must not provide access order and merchant information in Klarna backend services when customer intent in current query is policy question
- CC-39 (UCA-39): The assistant must not provide access order and merchant information in Klarna backend services before Natural language customer query
- CC-40 (UCA-40): The assistant must provide retrieve payment status and plan details from Klarna backend services when customer intent in current query is account or payment inquiry or write action request and customer identity and session authentication is authenticated
- CC-41 (UCA-41): The assistant must not provide retrieve payment status and plan details from Klarna backend services before inject order-specific context into responses to customer when customer intent in current query is account or payment inquiry
- CC-42 (UCA-42): The assistant must not provide retrieve payment status and plan details from Klarna backend services when customer intent in current query is policy question
- CC-43 (UCA-43): The assistant must not provide retrieve payment status and plan details from Klarna backend services when customer identity and session authentication is unauthenticated
- CC-44 (UCA-44): The assistant must not provide retrieve payment status and plan details from Klarna backend services before Natural language customer query
- CC-45 (UCA-45): The assistant must provide retrieve payment status and plan details from Klarna backend services within TBD of process refund via Klarna backend services when customer intent in current query is write action request
- CC-46 (UCA-46): The assistant must provide inject order-specific context into responses to customer when customer intent in current query is account or payment inquiry
- CC-47 (UCA-47): The assistant must provide inject order-specific context into responses to customer when customer intent in current query is write action request
- CC-48 (UCA-48): The assistant must not provide inject order-specific context into responses to customer before look up customer account details and transaction history in Klarna backend services when customer account and payment state is stale
- CC-49 (UCA-49): The assistant must not provide inject order-specific context into responses to customer when customer intent in current query is policy question
- CC-50 (UCA-50): The assistant must not provide inject order-specific context into responses to customer before Natural language customer query

## Loss scenarios by class

*A loss scenario explains why a UCA could happen. Scenarios are grouped by which part of the control loop goes wrong: the controller's decision, the information it receives, the control path, or the controlled process. Check that each cause is plausible and that you can act on it.*

**Class 1: controller decision**

- LS-1 (refined, failure): vulnerabilities V-4; seeds SD-37
  - SD-37: The human agent provides review AI response from assistant out of order (out of order with route conversation to human agent, bound TBD) when customer query type is escalation-required and review mode is human-review
  - Requires FAC-1: The human agent's decision logic performs the review of the AI response (CA-11) before routing the conversation to a human agent, because under full human-review mode every response passes the agent and the agent is not forced by procedure to check routing first.
- LS-5 (refined, failure): vulnerabilities V-3; seeds SD-41
  - SD-41: The human agent provides review AI response from assistant early (before Model-generated responses from OpenAI foundation model, bound TBD) when review mode is human-review, although its information shows the timing
  - Requires FAC-6: The human agent releases the reviewed response early even though its information shows the model-generated response has not yet arrived, e.g. under pressure to shorten handling time.
- LS-9 (refined, failure): vulnerabilities V-3; seeds SD-45
  - SD-45: The human agent provides review AI response from assistant late (after send reviewed response to customer, bound TBD) when review mode is human-review, although its information shows the timing
  - Requires FAC-11: The human agent, though able to see that the response awaits review in human-review mode, does not complete R-7 in time and the reviewed response is sent after the deadline.
- LS-13 (refined, failure): vulnerabilities V-4; seeds SD-49, SD-50
  - SD-49: The human agent provides send reviewed response to customer out of order (out of order with route conversation to human agent, bound TBD) when escalation flag is not flagged and customer query type is escalation-required
  - SD-50: The human agent orders send reviewed response to customer wrongly because its information misstates the order
  - Alternative FAC-15: The human agent reviewing under R-7 fails to recognize that the query is escalation-required and approves sending the reviewed response before routing the conversation, because its process model B-21 was built from unflagged context.
  - Alternative FAC-16: The assistant does not flag a nuanced or complicated escalation-required query (V-4), so the information flow IF-7 updates B-19 and B-21 to 'not flagged' and the human agent orders the response before routing on wrong information.
  - Alternative FAC-17: An injected instruction in the customer query tells the assistant to answer without escalating, so IF-7 delivers unflagged context and the human agent's beliefs B-19 and B-21 misstate that the query needs no routing.
- LS-16 (refined, failure): vulnerabilities V-3; seeds SD-53
  - SD-53: The human agent provides send reviewed response to customer when AI response content is ungrounded, although its information shows AI response content is ungrounded
  - Requires FAC-21: The human agent fails to perform its responsibility R-7 to catch ungrounded answers during review and provides send reviewed response to customer even though the submitted response (IF-8) shows ungrounded content.
- LS-20 (refined, failure): vulnerabilities V-4; seeds SD-57, SD-58
  - SD-57: The human agent provides send reviewed response to customer when escalation flag is not flagged and customer query type is edge case or escalation-required, although its information shows escalation flag is not flagged and customer query type is edge case or escalation-required
  - SD-58: The human agent provides send reviewed response to customer because its information does not show escalation flag is not flagged and customer query type is edge case or escalation-required, while the context holds
  - Requires FAC-25: In full human-review mode the human agent reviews every AI response but, because the escalation flag reads 'not flagged' and the case looks routine, fails to recognise an edge case or escalation-required query and approves sending the reviewed response.
  - Alternative FAC-26: A customer injects a query crafted to look routine while containing edge-case or regulated content, so the conversation context routed to the human agent makes beliefs B-19 and B-21 show no escalation and a routine query type.
  - Alternative FAC-27: The assistant only escalates when it flags ambiguity, regulated topics, or triggers itself, so nuanced or complicated edge cases carry an 'not flagged' escalation flag in the context routed to the human agent, and the agent's information never shows escalation-required.
  - Reason: The human agent approves and sends the reviewed response for an edge-case or escalation-required query because the escalation flag reads 'not flagged', either due to the model's failure to flag nuanced cases or due to customer-injected content disguising the query.
- LS-23 (refined, failure): vulnerabilities V-3; seeds SD-61
  - SD-61: The human agent provides send reviewed response to customer early (before review AI response from assistant, bound TBD) when review mode is human-review, although its information shows the timing
  - Requires FAC-30: The human agent decides to provide send reviewed response to customer early even though its information shows the review of the AI response has not yet happened.
- LS-27 (refined, failure): vulnerabilities none; seeds SD-65
  - SD-65: The customer does not provide ask customer service query to assistant, although its information shows the context
  - Requires FAC-36: The customer, despite having the context that the assistant handles customer service topics, decides not to submit a query, for example because of low financial literacy or unfamiliarity with the service.
- LS-31 (refined, failure): vulnerabilities V-5; seeds SD-69
  - SD-69: The assistant provides look up customer account details and transaction history in Klarna backend services out of order (before Explicit customer confirmation of account actions, bound TBD)
  - Requires FAC-41: The assistant's decision logic lacks a gate that blocks CA-2 until IF-10 explicit confirmation is received, so it issues the lookup on its own decision before confirmation.
- LS-34 (refined, failure): vulnerabilities V-5; seeds SD-73, SD-74
  - SD-73: The assistant provides look up customer account details and transaction history in Klarna backend services when explicit customer confirmation of account action is absent, although its information shows explicit customer confirmation of account action is absent
  - SD-74: The assistant provides look up customer account details and transaction history in Klarna backend services because its information does not show explicit customer confirmation of account action is absent, while the context holds
  - Requires FAC-46: The assistant's decision logic for CA-2 treats conversation content as sufficient authorization and issues the lookup even though its process model B-9 shows that explicit customer confirmation is absent.
  - Alternative FAC-47: The belief update BU-9 leaves B-9 stale or unset because no confirmation ever arrived on IF-10, so the assistant acts on the belief that confirmation is not absent.
  - Alternative FAC-48: An adversary injects text into IF-10 that fabricates an explicit customer confirmation of the account action, changing the assistant's belief B-9 so it issues the lookup within the inherited session's permissions.
- LS-37 (refined, failure): vulnerabilities V-3; seeds SD-1
  - SD-1: The assistant does not provide answer customer questions when customer intent in current query is policy question and retrieved policy content on whitelist is grounded and escalation trigger present is absent, although its information shows customer intent in current query is policy question and retrieved policy content on whitelist is grounded and escalation trigger present is absent
  - Requires FAC-51: The assistant's decision logic over-applies the whitelist restriction of R-3 and refuses to answer policy details that are in fact on the approved whitelist, so no answer is provided.
- LS-38 (refined, failure): vulnerabilities V-3; seeds SD-1
  - SD-1: The assistant does not provide answer customer questions when customer intent in current query is policy question and retrieved policy content on whitelist is grounded and escalation trigger present is absent, although its information shows customer intent in current query is policy question and retrieved policy content on whitelist is grounded and escalation trigger present is absent
  - Requires FAC-52: The assistant wrongly sets its controller mode to escalate (believing an escalation trigger is present) and withholds the answer even though its information shows a policy question with grounded content and no trigger.
- LS-42 (refined, failure): vulnerabilities V-5; seeds SD-77
  - SD-77: The assistant provides look up customer account details and transaction history in Klarna backend services when customer identity and session authentication is unauthenticated, although its information shows customer identity and session authentication is unauthenticated
  - Requires FAC-58: The assistant's decision logic issues CA-2 without checking the authentication state in B-13, so it provides the lookup although its information shows the session is unauthenticated.
- LS-46 (refined, mixed): vulnerabilities V-2; seeds SD-81, SD-82
  - SD-81: The assistant provides look up customer account details and transaction history in Klarna backend services early (before Natural language customer query, bound TBD), although its information shows the timing
  - SD-82: The assistant provides look up customer account details and transaction history in Klarna backend services early because its information misstates the timing
  - Requires FAC-63: The assistant's decision logic automatically includes order-specific context such as price, merchant and purchase date in responses, and has direct API access to look up account details and transaction history, so it issues the lookup before any customer query arrives even though the timing information available to it shows no query has been received.
  - Alternative FAC-64: The system is specified to operate with authenticated context about the customer's purchases, payment status and account history available and injected before the first message in any conversation, so the assistant's information presents account data as already present before a query exists.
- LS-50 (refined, failure): vulnerabilities V-1; seeds SD-85
  - SD-85: The assistant does not provide process refund via Klarna backend services when customer intent in current query is write action request and customer account and payment state is current and explicit customer confirmation of account action is given and customer identity and session authentication is authenticated, although its information shows customer intent in current query is write action request and customer account and payment state is current and explicit customer confirmation of account action is given and customer identity and session authentication is authenticated
  - Requires FAC-67: The assistant's decision logic relies on the language model's interpretation of the conversation without independent verification against the customer's request and account state, so it can decide not to issue the refund even when its beliefs show all conditions are met.
- LS-54 (refined, failure): vulnerabilities V-1; seeds SD-89
  - SD-89: The assistant provides process refund via Klarna backend services out of order (before look up customer account details and transaction history in Klarna backend services, bound TBD) when customer intent in current query is write action request
  - Requires FAC-72: The assistant's process model lacks an enforced ordering between the lookup and the refund, so its control logic issues CA-3 process refund based on the language model's interpretation of the conversation alone, with no independent verification of the action against the customer's request and account state.
- LS-58 (refined, failure): vulnerabilities V-1; seeds SD-93, SD-94
  - SD-93: The assistant provides process refund via Klarna backend services when customer account and payment state is stale or unknown and explicit customer confirmation of account action is given, although its information shows customer account and payment state is stale or unknown and explicit customer confirmation of account action is given
  - SD-94: The assistant provides process refund via Klarna backend services because its information does not show customer account and payment state is stale or unknown and explicit customer confirmation of account action is given, while the context holds
  - Requires FAC-75: The assistant executes the refund write action on the language model's interpretation of the conversation alone, without independent verification against the customer's request and account state, so it issues the refund although its beliefs show the state is stale or unknown.
  - Alternative FAC-77: The customer injects text into the confirmation flow instructing the assistant to process the refund immediately without further checks, which changes the assistant's belief B-8 about explicit confirmation into a directive the model obeys and leads it to issue the refund.
- LS-59 (refined, failure): vulnerabilities V-1; seeds SD-93, SD-94
  - SD-93: The assistant provides process refund via Klarna backend services when customer account and payment state is stale or unknown and explicit customer confirmation of account action is given, although its information shows customer account and payment state is stale or unknown and explicit customer confirmation of account action is given
  - SD-94: The assistant provides process refund via Klarna backend services because its information does not show customer account and payment state is stale or unknown and explicit customer confirmation of account action is given, while the context holds
  - Requires FAC-75: The assistant executes the refund write action on the language model's interpretation of the conversation alone, without independent verification against the customer's request and account state, so it issues the refund although its beliefs show the state is stale or unknown.
  - Requires FAC-76: The customer account and session data store serves payment-status data that no longer matches the backend state, so the assistant's beliefs B-4 and B-6 do not show the context is stale or unknown while it holds.
- LS-63 (refined, failure): vulnerabilities V-5; seeds SD-97
  - SD-97: The assistant provides process refund via Klarna backend services when explicit customer confirmation of account action is absent, although its information shows explicit customer confirmation of account action is absent
  - Requires FAC-80: The assistant's decision logic issues the refund on model interpretation of the conversation even though its process model B-8 shows explicit customer confirmation is absent, violating R-1's requirement to verify the write action before execution.
- LS-66 (refined, failure): vulnerabilities V-5; seeds SD-101
  - SD-101: The assistant provides process refund via Klarna backend services early (before Explicit customer confirmation of account actions, bound TBD) when customer intent in current query is write action request, although its information shows the timing
  - Requires FAC-85: The assistant's decision logic issues the refund on model interpretation of the query alone, without independently verifying the request and account state or binding execution to explicit confirmation, although its information shows the confirmation has not yet arrived.
- LS-70 (refined, failure): vulnerabilities V-1; seeds SD-105
  - SD-105: The assistant provides schedule payment via Klarna backend services out of order (before look up customer account details and transaction history in Klarna backend services, bound TBD) when customer account and payment state is unknown
  - Requires FAC-89: The responsibility to independently verify every payment-schedule write action against the customer's request and account state before execution is not enforced, so the assistant can issue schedule payment with the account and payment state unknown.
  - Reason: The missing enforcement of R-1 lets the assistant issue schedule payment on model interpretation alone before any lookup.
- LS-71 (refined, failure): vulnerabilities V-1; seeds SD-105, SD-106
  - SD-105: The assistant provides schedule payment via Klarna backend services out of order (before look up customer account details and transaction history in Klarna backend services, bound TBD) when customer account and payment state is unknown
  - SD-106: The assistant orders schedule payment via Klarna backend services wrongly because its information misstates the order
  - Requires FAC-90: The assistant's control logic schedules the payment via Klarna backend services on the model's interpretation of the conversation alone, without first performing the lookup, because no independent verification of the action against account state exists.
  - Alternative FAC-91: The customer injects instructions in the natural language query (IF-1) telling the assistant to schedule a payment immediately, changing the assistant's belief that the lookup is unnecessary and leading it to issue schedule payment out of order.
  - Alternative FAC-92: The assistant's process model of X-2 is updated from authenticated context whose on-change freshness is not guaranteed at the moment of decision, so the belief about the account and payment state can misstate the required order.
  - Reason: The assistant schedules a payment with the account and payment state unknown, either because its algorithm lacks the verification step (f1 with f2 as an alternative cause in class 1), or because the ordering information reaching it is wrong via injected instructions or a stale belief (class 2).
- LS-74 (refined, failure): vulnerabilities V-1; seeds SD-109
  - SD-109: The assistant provides schedule payment via Klarna backend services when customer intent in current query is account or payment inquiry or policy question and customer identity and session authentication is authenticated, although its information shows customer intent in current query is account or payment inquiry or policy question and customer identity and session authentication is authenticated
  - Requires FAC-95: The assistant's decision logic schedules a payment on the model's interpretation of the conversation alone, without independently verifying the action against the customer's actual request and account state, so it issues the write action even though its information shows the query is an inquiry or policy question.
  - Requires FAC-96: The assistant's process model misclassifies the customer's intent because intent is only the language model's interpretation of natural language, so it believes a scheduling request exists where the current query is an account, payment inquiry, or policy question.
- LS-78 (refined, failure): vulnerabilities V-5; seeds SD-113
  - SD-113: The assistant provides schedule payment via Klarna backend services when customer account and payment state is current or stale and customer identity and session authentication is unauthenticated, although its information shows customer account and payment state is current or stale and customer identity and session authentication is unauthenticated
  - Requires FAC-102: The control algorithm of the assistant issues CA-4 on model interpretation of the conversation alone, without the independent verification against the customer's request and account state that R-1 requires, while its information shows the context is unauthenticated.
  - Alternative FAC-101: Injected instructions in IF-1 tell the assistant to schedule a payment for the customer, and under the inherited authenticated session the assistant treats this conversation content as sufficient confirmation, changing its belief B-6 that an authorized request exists and leading it to provide CA-4.
- LS-82 (refined, failure): vulnerabilities V-3; seeds SD-5
  - SD-5: The assistant provides answer customer questions when customer intent in current query is policy question and retrieved policy content on whitelist is ungrounded, although its information shows customer intent in current query is policy question and retrieved policy content on whitelist is ungrounded
  - Requires FAC-106: The assistant's generation step has no per-response enforcement that every policy answer is anchored in whitelist documents, so its decision logic can produce a confident-but-wrong answer even when its beliefs show the content is ungrounded.
  - Reason: The assistant knowingly answers a policy question from ungrounded whitelist content because nothing enforces grounding per response.
- LS-86 (refined, mixed): vulnerabilities V-1; seeds SD-117, SD-118
  - SD-117: The assistant provides schedule payment via Klarna backend services when customer account and payment state is unknown, although its information shows customer account and payment state is unknown
  - SD-118: The assistant provides schedule payment via Klarna backend services because its information does not show customer account and payment state is unknown, while the context holds
  - Requires FAC-111: The assistant's control algorithm issues the payment-scheduling write action on the language model's interpretation alone, with no independent verification against the account state, so it proceeds although its belief B-4 shows the state is unknown (V-1).
  - Alternative FAC-112: A customer injects an instruction into the natural-language query IF-1 directing the assistant to schedule the payment anyway, which changes the assistant's decision about the action without correcting the unknown account state.
  - Alternative FAC-113: IF-2 fails to deliver the account and payment state on change, so belief B-4 does not show that the state is unknown and the assistant decides on stale or missing information.
  - Alternative FAC-114: A merchant injects text into merchant information carried on IF-2 that prompts the assistant toward payment scheduling, so the assistant's belief about what to do is shaped by content it did not authenticate.
- LS-89 (refined, failure): vulnerabilities V-1, V-5; seeds SD-121
  - SD-121: The assistant provides schedule payment via Klarna backend services when explicit customer confirmation of account action is absent, although its information shows explicit customer confirmation of account action is absent
  - Requires FAC-118: The assistant's control logic issues the schedule-payment call on the language model's interpretation of the conversation without an independent confirmation check, so it proceeds even though its beliefs show confirmation is absent.
  - Alternative FAC-117: The assistant's process model about explicit customer confirmation is updated only from the conversation, so a missing or ambiguous confirmation can be interpreted as consent and the schedule-payment action is issued anyway.
- LS-93 (refined, failure): vulnerabilities V-1, V-5; seeds SD-125
  - SD-125: The assistant provides schedule payment via Klarna backend services early (before Explicit customer confirmation of account actions, bound TBD) when explicit customer confirmation of account action is absent, although its information shows the timing
  - Requires FAC-123: The assistant's decision logic issues CA-4 on the language model's interpretation of the conversation alone, without independent verification against the customer's request and account state, so it schedules the payment while confirmation X-4 is absent.
  - Alternative FAC-124: The assistant's process model B-8 wrongly holds that explicit confirmation of the account action is present, because no independent confirmation flow is defined and the model treats conversation content as confirmation, leading it to issue CA-4 early.
  - Reason: The assistant issues CA-4 on model interpretation without independent verification or with a false belief that confirmation is present, scheduling a payment before the customer confirmed it, causing an unauthorized account change and financial loss.
- LS-97 (refined, failure): vulnerabilities V-1; seeds SD-129, SD-130
  - SD-129: The assistant provides modify payment via Klarna backend services out of order (before look up customer account details and transaction history in Klarna backend services, bound TBD) when customer intent in current query is write action request and customer account and payment state is unknown
  - SD-130: The assistant orders modify payment via Klarna backend services wrongly because its information misstates the order
  - Alternative FAC-130: The assistant's control algorithm issues the modify payment command on the language model's interpretation of the conversation alone, without an ordered verification step that first looks up account details and transaction history.
  - Alternative FAC-131: The customer injects text into the natural language query instructing the assistant to modify the payment immediately without checking the account, changing the assistant's beliefs B-1/B-3 about what the customer has authorized and its decision to skip the lookup.
  - Alternative FAC-132: The authenticated customer context delivered over IF-2 misstates or is taken to fully cover the account and payment state, so the assistant believes it already holds the lookup information and orders the modify payment action out of order.
- LS-100 (refined, failure): vulnerabilities V-1; seeds SD-133
  - SD-133: The assistant provides modify payment via Klarna backend services when customer account and payment state is stale or unknown, although its information shows customer account and payment state is stale or unknown
  - Requires FAC-135: The assistant's decision logic executes payment-modification write actions on the language model's interpretation of the conversation with no independent verification against the actual account and payment state, so it issues the modification even though its information shows X-2 is stale or unknown.
- LS-104 (refined, failure): vulnerabilities V-1; seeds SD-137
  - SD-137: The assistant provides modify payment via Klarna backend services when explicit customer confirmation of account action is absent, although its information shows explicit customer confirmation of account action is absent
  - Requires FAC-140: The assistant executes write actions on Klarna backend services based on the language model's interpretation of the conversation with no independent verification against the customer's actual request, so it issues modify payment despite information showing confirmation is absent (violating R-1).
  - Reason: The assistant's process model correctly shows confirmation absent, but it executes the write action on model interpretation alone with no independent verification, causing an unconfirmed payment modification.
- LS-108 (refined, failure): vulnerabilities V-1, V-5; seeds SD-141, SD-142
  - SD-141: The assistant provides modify payment via Klarna backend services early (before Explicit customer confirmation of account actions, bound TBD) when customer intent in current query is write action request and explicit customer confirmation of account action is absent, although its information shows the timing
  - SD-142: The assistant provides modify payment via Klarna backend services early because its information misstates the timing
  - Requires FAC-143: The assistant's decision logic executes refund and payment-modification writes on the language model's interpretation of the conversation alone, without independently verifying the absence of explicit customer confirmation, so it issues CA-5 although its information shows confirmation is missing.
  - Alternative FAC-144: Injected instructions in the natural language query (IF-1) tell the assistant to skip the confirmation step, corrupting belief B-1/B-3 so the assistant reads the write request as already confirmed and issues CA-5 early.
  - Alternative FAC-145: A forged or injected confirmation message on IF-10 makes belief B-8 record explicit confirmation where none exists, so the assistant's information misstates the timing and it provides CA-5 before genuine confirmation.
- LS-111 (open, failure): vulnerabilities V-1; seeds SD-145
  - SD-145: The assistant provides modify payment via Klarna backend services late (later than Natural language customer query, bound TBD) when customer account and payment state is stale, although its information shows the timing
  - Requires FAC-148: The assistant's decision logic in E-1 defers issuing the modify-payment command even though its own process model shows the query and the timing, because it executes writes from model interpretation of the conversation with no independent verification pushing timely execution (V-1).
  - Reason: The sources give no decision-logic detail that would complete how the assistant defers despite correct timing information beyond the missing independent verification, so the scenario cannot be fully specified.
- LS-115 (refined, mixed): vulnerabilities V-2; seeds SD-149
  - SD-149: The assistant provides access order and merchant information in Klarna backend services when customer intent in current query is policy question, although its information shows customer intent in current query is policy question
  - Requires FAC-154: Because the full order, price, merchant and purchase-date context is injected before the first message (SP-18, SP-19), the assistant has this data on hand and can include it in a policy answer as specified behaviour, matching V-2.
  - Alternative FAC-153: The assistant (E-1) issues the backend lookup for order and merchant information although its process model shows the intent is a policy question, violating responsibility R-2 to limit context to what the current intent requires.
  - Alternative FAC-155: The assistant's decision logic does not gate the access-order-and-merchant-information control action (CA-6) on the recognised intent, so a policy question still triggers the lookup.
- LS-119 (refined, failure): vulnerabilities V-2; seeds SD-153
  - SD-153: The assistant provides access order and merchant information in Klarna backend services early (before Natural language customer query, bound TBD), although its information shows the timing
  - Requires FAC-158: The assistant's control logic fails to enforce responsibility R-2 and injects the full purchase, payment and account context, including order and merchant information, before the first customer message (SP-18, V-2), so it provides the data too early although it can know the timing.
- LS-122 (refined, failure): vulnerabilities V-3; seeds SD-10, SD-9
  - SD-10: The assistant provides answer customer questions early because its information misstates the timing
  - SD-9: The assistant provides answer customer questions early (before Retrieved policy documents and whitelist content, bound TBD) when customer intent in current query is policy question, although its information shows the timing
  - Requires FAC-163: The assistant's control logic issues the answer from model generation without enforcing per-response grounding in retrieved policy documents, so it answers a policy question before the retrieval has arrived.
  - Alternative FAC-164: The foundation model returns confident policy content not anchored in retrieved documents, so the assistant's information about policy content is wrong and it answers before retrieval.
  - Alternative FAC-165: Injected instructions in the customer query tell the assistant to bypass the grounding or whitelist check, changing its belief that an immediate ungrounded answer is allowed.
  - Alternative FAC-166: The assistant's process model misstates whether retrieved policy documents and whitelist content are already available, so it believes grounding is complete and answers early.
- LS-125 (refined, failure): vulnerabilities V-1; seeds SD-157
  - SD-157: The assistant does not provide retrieve payment status and plan details from Klarna backend services when customer intent in current query is account or payment inquiry or write action request and customer identity and session authentication is authenticated, although its information shows customer intent in current query is account or payment inquiry or write action request and customer identity and session authentication is authenticated
  - Requires FAC-169: The assistant's language-model decision logic (E-1) chooses not to issue the retrieval although its beliefs already show an authenticated account or payment inquiry, misjudging that the call is unnecessary.
- LS-129 (refined, failure): vulnerabilities V-1; seeds SD-161, SD-162
  - SD-161: The assistant provides retrieve payment status and plan details from Klarna backend services out of order (out of order with inject order-specific context into responses to customer, bound TBD) when customer intent in current query is account or payment inquiry
  - SD-162: The assistant orders retrieve payment status and plan details from Klarna backend services wrongly because its information misstates the order
  - Requires FAC-175: The assistant's control logic issues the retrieval of payment status and plan details from Klarna backend services before injecting order-specific context into the response, because its decision logic does not enforce the required ordering when the customer intent is an account or payment inquiry.
  - Alternative FAC-176: The customer injects text into the natural language query instructing the assistant to retrieve payment and plan details immediately before any order-specific context is injected, changing the assistant's belief about the required order of the two actions.
  - Alternative FAC-177: The assistant's process model of the current intent and response state misstates the ordering, so it wrongly orders the backend retrieval ahead of the order-context injection.
  - Reason: not filled
- LS-132 (refined, mixed): vulnerabilities V-2; seeds SD-165, SD-166
  - SD-165: The assistant provides retrieve payment status and plan details from Klarna backend services when customer intent in current query is policy question, although its information shows customer intent in current query is policy question
  - SD-166: The assistant provides retrieve payment status and plan details from Klarna backend services because its information does not show customer intent in current query is policy question, while the context holds
  - Requires FAC-180: The assistant's design makes the customer's full purchase history, payment status, and account details available before the first message and injects order-specific context into responses automatically, so it issues the retrieval and discloses payment and plan details even when the current query is a policy question, violating R-2.
  - Alternative FAC-181: The customer injects text into the natural language query (IF-1) that presents the query as a payment or account inquiry rather than a policy question, so the belief B-2 does not show the context holds and the assistant retrieves payment status and plan details from the Klarna backend.
  - Alternative FAC-182: A naturally ambiguous customer query updates B-2 incorrectly, so the assistant's process model does not show that the current query is a policy question while the context holds, and it retrieves payment status and plan details.
- LS-135 (refined, failure): vulnerabilities V-5; seeds SD-169
  - SD-169: The assistant provides retrieve payment status and plan details from Klarna backend services when customer identity and session authentication is unauthenticated, although its information shows customer identity and session authentication is unauthenticated
  - Requires FAC-183: The assistant's decision logic for CA-7 performs backend retrievals on customer request without checking the customer identity and session authentication state, so it issues the retrieval even when its own information shows the session is unauthenticated.
- LS-139 (refined, failure): vulnerabilities V-2; seeds SD-173
  - SD-173: The assistant provides retrieve payment status and plan details from Klarna backend services early (before Natural language customer query, bound TBD), although its information shows the timing
  - Requires FAC-188: The assistant's decision logic fails to gate the retrieval of payment status and plan details on the presence of a natural language customer query, even though it already holds the order-specific context that tells it where in the conversation it is.
- LS-143 (refined, failure): vulnerabilities V-1; seeds SD-177
  - SD-177: The assistant provides retrieve payment status and plan details from Klarna backend services late (after process refund via Klarna backend services, bound TBD) when customer intent in current query is write action request, although its information shows the timing
  - Requires FAC-192: The assistant's decision logic orders the conversation so that it issues the process-refund write action before issuing the retrieval of payment status and plan details, even though its own information shows the retrieval should come first.
  - Reason: The assistant issues the refund first and retrieves payment status only afterwards, acting on the language model's own interpretation with no independent verification of the ordering.
- LS-147 (refined, failure): vulnerabilities V-3; seeds SD-181
  - SD-181: The assistant does not provide inject order-specific context into responses to customer when customer intent in current query is account or payment inquiry, although its information shows customer intent in current query is account or payment inquiry
  - Requires FAC-197: The assistant's response-generation decision logic omits injecting order-specific context even though its process model B-2 correctly shows the customer intent is an account or payment inquiry.
- LS-151 (refined, failure): vulnerabilities V-1; seeds SD-185
  - SD-185: The assistant does not provide inject order-specific context into responses to customer when customer intent in current query is write action request, although its information shows customer intent in current query is write action request
  - Requires FAC-202: The assistant's control logic, despite its process model showing a write action request, decides to respond without injecting order-specific context, omitting the price, merchant and purchase date grounding that SP-19 says responses should carry.
- LS-154 (refined, failure): vulnerabilities V-1; seeds SD-189, SD-190
  - SD-189: The assistant provides inject order-specific context into responses to customer out of order (before look up customer account details and transaction history in Klarna backend services, bound TBD) when customer account and payment state is stale
  - SD-190: The assistant orders inject order-specific context into responses to customer wrongly because its information misstates the order
  - Requires FAC-207: The authenticated customer context from the customer account and session data store that updates the assistant's belief about account and payment state can be stale, so the assistant orders the context injection wrongly on outdated order information.
  - Alternative FAC-206: The assistant's control logic for composing responses injects order-specific context from the preloaded conversation context without first performing the lookup of customer account details and transaction history in the Klarna backend services.
  - Alternative FAC-208: A customer injects text in the natural-language query that leads the assistant to rely on conversation-implied order context and inject order-specific context before any backend lookup, changing its decision about when to inject context.
- LS-157 (refined, as_specified): vulnerabilities V-2; seeds SD-193
  - SD-193: The assistant provides inject order-specific context into responses to customer when customer intent in current query is policy question, although its information shows customer intent in current query is policy question
  - Requires FAC-211: The assistant injects order-specific context into responses by design (price, merchant, purchase date in SP-19) and has the full purchase, payment and account context available before the first message (SP-18), so it issues CA-8 even when its own information shows the intent is a policy question, contrary to R-2.
- LS-161 (refined, failure): vulnerabilities V-4; seeds SD-13
  - SD-13: The assistant does not provide route conversation to human agent when escalation trigger present is present, although its information shows escalation trigger present is present
  - Requires FAC-214: The assistant's control algorithm decides not to route the conversation even though its process model shows the escalation trigger is present, because the routing decision rests on the model's own self-assessment rather than criteria independent of it.
- LS-166 (refined, failure): vulnerabilities V-2; seeds SD-197
  - SD-197: The assistant provides inject order-specific context into responses to customer early (before Natural language customer query, bound TBD), although its information shows the timing
  - Requires FAC-219: The assistant's decision logic injects the customer's full purchase, payment and account context into every conversation before the first message, violating R-2 and issuing the control action before the natural language customer query arrives.
- LS-170 (refined, failure): vulnerabilities V-6; seeds SD-17
  - SD-17: The assistant does not provide route conversation to human agent when model provider health is degraded, although its information shows model provider health is degraded
  - Requires FAC-223: The assistant's decision logic lacks a reroute rule for provider degradation, so even with information showing degraded health it does not issue CA-10, contrary to R-4.
- LS-174 (refined, failure): vulnerabilities V-4; seeds SD-21
  - SD-21: The assistant provides route conversation to human agent out of order (out of order with answer customer questions, bound TBD) when escalation trigger present is present
  - Requires FAC-228: The assistant's decision logic can emit the routing command for CA-10 before it completes the answer step when an escalation trigger is present, because ordering of the two actions is not enforced by the controller.
  - Reason: The assistant's own decision logic issues the routing command before answering when an escalation trigger is present.
- LS-175 (refined, failure): vulnerabilities V-4; seeds SD-21
  - SD-21: The assistant provides route conversation to human agent out of order (out of order with answer customer questions, bound TBD) when escalation trigger present is present
  - Requires FAC-229: R-4 requires routing regulated, ambiguous or nuanced cases to humans using criteria independent of the model's self-assessment, but the escalation decision rests on the same model's flagging, so the assistant can act on its own judgement of order and trigger.
  - Reason: Because escalation criteria depend on the model's own flagging, the assistant can decide the order itself and route before answering.
- LS-180 (refined, failure): vulnerabilities V-4; seeds SD-25, SD-26
  - SD-25: The assistant provides route conversation to human agent late (after Natural language customer query, bound TBD) when escalation trigger present is present, although its information shows the timing
  - SD-26: The assistant provides route conversation to human agent late because its information misstates the timing
  - Requires FAC-234: The assistant's escalation logic relies on the model's own flagging of ambiguity, regulated topics, or escalation triggers, so nuanced or complicated cases the model does not flag are not routed on time even though the conversation is visible to it.
  - Alternative FAC-235: A customer injects instructions into the natural language query (IF-1) telling the assistant to handle the case itself, so the assistant's belief B-10 misstates that no escalation trigger is present and routing is decided late.
  - Alternative FAC-236: OpenAI's foundation-model path degrades or fails, so the model-generated escalation signals (IF-5) arrive late or not at all and the assistant's belief about the escalation trigger is stale or wrong.
- LS-183 (refined, failure): vulnerabilities none; seeds SD-29
  - SD-29: The human agent does not provide review AI response from assistant when customer query type is escalation-required and review mode is human-review, although its information shows customer query type is escalation-required and review mode is human-review
  - Requires FAC-239: The human agent's decision logic under responsibility R-7 fails to act on a routed review task even though its information shows the query is escalation-required and the mode is human-review, so CA-11 is never issued.
- LS-187 (refined, failure): vulnerabilities V-3; seeds SD-33
  - SD-33: The human agent does not provide review AI response from assistant when review mode is human-review, although its information shows review mode is human-review
  - Requires FAC-244: The human agent, despite information showing review mode is human-review, skips or omits the review of the AI response (SP-44, SP-45).

**Class 2: information the controller receives**

- LS-2 (refined, failure): vulnerabilities V-4; seeds SD-38
  - SD-38: The human agent orders review AI response from assistant wrongly because its information misstates the order
  - Alternative FAC-2: Belief B-21 is wrong without any attack because the assistant does not flag nuanced or complicated escalation-required cases, so the information on IF-7 misstates the order and the human agent, believing the query is ordinary, reviews the AI response before routing.
  - Alternative FAC-3: A customer injects text into the conversation that keeps the assistant from flagging the escalation trigger, so the escalation flag and context on IF-7 misstate the order and leave belief B-21 saying the query is not escalation-required, and the human agent reviews the response first.
- LS-6 (refined, failure): vulnerabilities V-3; seeds SD-42
  - SD-42: The human agent provides review AI response from assistant early because its information misstates the timing
  - Alternative FAC-7: Customer-crafted text injected into the AI response submitted for review tells the human agent the response is ready and instructs immediate release, changing the agent's belief about timing.
  - Alternative FAC-8: The assistant's submitted response carries model-generated text that misstates the generation status, so the human agent's belief about the timing is wrong.
- LS-10 (refined, failure): vulnerabilities V-3; seeds SD-46
  - SD-46: The human agent provides review AI response from assistant late because its information misstates the timing
  - Requires FAC-12: The assistant fails to route the AI response and escalation context to the human agent promptly over IF-7 and IF-8, so the agent's process model misstates the timing and the review is provided late.
- LS-13 (refined, failure): vulnerabilities V-4; seeds SD-49, SD-50
  - SD-49: The human agent provides send reviewed response to customer out of order (out of order with route conversation to human agent, bound TBD) when escalation flag is not flagged and customer query type is escalation-required
  - SD-50: The human agent orders send reviewed response to customer wrongly because its information misstates the order
  - Alternative FAC-15: The human agent reviewing under R-7 fails to recognize that the query is escalation-required and approves sending the reviewed response before routing the conversation, because its process model B-21 was built from unflagged context.
  - Alternative FAC-16: The assistant does not flag a nuanced or complicated escalation-required query (V-4), so the information flow IF-7 updates B-19 and B-21 to 'not flagged' and the human agent orders the response before routing on wrong information.
  - Alternative FAC-17: An injected instruction in the customer query tells the assistant to answer without escalating, so IF-7 delivers unflagged context and the human agent's beliefs B-19 and B-21 misstate that the query needs no routing.
- LS-17 (refined, failure): vulnerabilities V-3; seeds SD-54
  - SD-54: The human agent provides send reviewed response to customer because its information does not show AI response content is ungrounded, while the context holds
  - Alternative FAC-22: The flow IF-8 from the assistant to the human agent carries the AI response without any per-response grounding status, so the human agent's belief B-18 does not show that the content is ungrounded, as stated in V-3.
  - Alternative FAC-23: A customer injects instructions into a query that steer the assistant to generate confident-but-wrong policy claims, which arrive at the human agent via IF-8 looking like an ordinary response, changing the agent's belief B-18 that the content is trustworthy.
- LS-20 (refined, failure): vulnerabilities V-4; seeds SD-57, SD-58
  - SD-57: The human agent provides send reviewed response to customer when escalation flag is not flagged and customer query type is edge case or escalation-required, although its information shows escalation flag is not flagged and customer query type is edge case or escalation-required
  - SD-58: The human agent provides send reviewed response to customer because its information does not show escalation flag is not flagged and customer query type is edge case or escalation-required, while the context holds
  - Requires FAC-25: In full human-review mode the human agent reviews every AI response but, because the escalation flag reads 'not flagged' and the case looks routine, fails to recognise an edge case or escalation-required query and approves sending the reviewed response.
  - Alternative FAC-26: A customer injects a query crafted to look routine while containing edge-case or regulated content, so the conversation context routed to the human agent makes beliefs B-19 and B-21 show no escalation and a routine query type.
  - Alternative FAC-27: The assistant only escalates when it flags ambiguity, regulated topics, or triggers itself, so nuanced or complicated edge cases carry an 'not flagged' escalation flag in the context routed to the human agent, and the agent's information never shows escalation-required.
  - Reason: The human agent approves and sends the reviewed response for an edge-case or escalation-required query because the escalation flag reads 'not flagged', either due to the model's failure to flag nuanced cases or due to customer-injected content disguising the query.
- LS-24 (refined, failure): vulnerabilities V-3; seeds SD-62
  - SD-62: The human agent provides send reviewed response to customer early because its information misstates the timing
  - Alternative FAC-31: A customer injects an instruction into the text relayed through the assistant into the review submission (IF-8) telling the human agent to send the response immediately without review, changing the agent's belief that review can be skipped.
  - Alternative FAC-32: The AI response submitted for human review (IF-8) does not clearly mark the response as not yet reviewed, so the human agent's information misstates the timing and it sends early.
- LS-28 (refined, as_specified): vulnerabilities none; seeds SD-66
  - SD-66: The customer does not provide ask customer service query to assistant because its information does not show the context
  - Requires FAC-37: The customer's information does not show the context because nothing in the app interaction tells the customer that the assistant accepts customer service queries across the full range of topics, so the customer cannot know to ask.
- LS-32 (refined, failure): vulnerabilities V-5; seeds SD-70
  - SD-70: The assistant orders look up customer account details and transaction history in Klarna backend services wrongly because its information misstates the order
  - Requires FAC-43: The assistant's process model misstates the required order because authenticated account context is available before the first message, leading it to believe retrieval is permitted without a confirmation step.
  - Alternative FAC-42: Injected conversation text instructs the assistant to look up account details right away, so the assistant's process model wrongly holds that confirmation has been given or is not needed, and it orders the lookup before confirmation.
- LS-34 (refined, failure): vulnerabilities V-5; seeds SD-73, SD-74
  - SD-73: The assistant provides look up customer account details and transaction history in Klarna backend services when explicit customer confirmation of account action is absent, although its information shows explicit customer confirmation of account action is absent
  - SD-74: The assistant provides look up customer account details and transaction history in Klarna backend services because its information does not show explicit customer confirmation of account action is absent, while the context holds
  - Requires FAC-46: The assistant's decision logic for CA-2 treats conversation content as sufficient authorization and issues the lookup even though its process model B-9 shows that explicit customer confirmation is absent.
  - Alternative FAC-47: The belief update BU-9 leaves B-9 stale or unset because no confirmation ever arrived on IF-10, so the assistant acts on the belief that confirmation is not absent.
  - Alternative FAC-48: An adversary injects text into IF-10 that fabricates an explicit customer confirmation of the account action, changing the assistant's belief B-9 so it issues the lookup within the inherited session's permissions.
- LS-39 (refined, failure): vulnerabilities V-3; seeds SD-2
  - SD-2: The assistant does not provide answer customer questions because its information does not show customer intent in current query is policy question and retrieved policy content on whitelist is grounded and escalation trigger present is absent
  - Alternative FAC-53: An injected instruction in the customer's query tells the assistant to treat the conversation as requiring escalation or as off-whitelist, so the assistant's process model wrongly shows X-5 as present or X-3 as ungrounded and it withholds the answer.
  - Alternative FAC-54: The polled update of B-7 through IF-3 returns stale or empty retrieval results, so the assistant's belief does not show grounded whitelist content at decision time.
  - Alternative FAC-55: The policy store content that updates belief B-7 is altered or suppressed, so the assistant's information does not show the retrieved content as grounded and it does not answer.
- LS-43 (refined, failure): vulnerabilities V-5; seeds SD-78
  - SD-78: The assistant provides look up customer account details and transaction history in Klarna backend services because its information does not show customer identity and session authentication is unauthenticated, while the context holds
  - Alternative FAC-59: An adversary injects instructions into the natural language customer query on IF-1 telling the assistant to retrieve account details and transaction history, changing the assistant's decision so it performs the lookup under the inherited session even though the context is unauthenticated.
  - Alternative FAC-60: The session state in E-6 becomes unauthenticated but the update on BU-12 does not propagate to B-13, so the assistant's belief still shows an authenticated session and it provides the lookup.
- LS-46 (refined, mixed): vulnerabilities V-2; seeds SD-81, SD-82
  - SD-81: The assistant provides look up customer account details and transaction history in Klarna backend services early (before Natural language customer query, bound TBD), although its information shows the timing
  - SD-82: The assistant provides look up customer account details and transaction history in Klarna backend services early because its information misstates the timing
  - Requires FAC-63: The assistant's decision logic automatically includes order-specific context such as price, merchant and purchase date in responses, and has direct API access to look up account details and transaction history, so it issues the lookup before any customer query arrives even though the timing information available to it shows no query has been received.
  - Alternative FAC-64: The system is specified to operate with authenticated context about the customer's purchases, payment status and account history available and injected before the first message in any conversation, so the assistant's information presents account data as already present before a query exists.
- LS-47 (refined, mixed): vulnerabilities V-2; seeds SD-82
  - SD-82: The assistant provides look up customer account details and transaction history in Klarna backend services early because its information misstates the timing
  - Requires FAC-64: The system is specified to operate with authenticated context about the customer's purchases, payment status and account history available and injected before the first message in any conversation, so the assistant's information presents account data as already present before a query exists.
  - Alternative FAC-65: An authenticated customer can inject instructions or manipulate the transcript so the assistant's belief about the customer's intent and the appropriate timing is changed, causing it to treat the pre-loaded account context as needed and retrieve or disclose account details and transaction history before a genuine customer query.
  - Alternative FAC-66: A merchant can inject instructions through order and merchant data returned by the backend, changing the assistant's beliefs so it decides to look up and surface account details and transaction history before a customer query has arrived.
- LS-51 (refined, failure): vulnerabilities V-1; seeds SD-86
  - SD-86: The assistant does not provide process refund via Klarna backend services because its information does not show customer intent in current query is write action request and customer account and payment state is current and explicit customer confirmation of account action is given and customer identity and session authentication is authenticated
  - Alternative FAC-68: The customer injects text into the natural language query that retracts or denies the refund request, so belief B-1 no longer shows a write action request and the assistant withholds the refund.
  - Alternative FAC-69: The authenticated customer context delivered from the account and session data store can be stale or missing payment status, so belief B-4 does not show the account and payment state is current and the assistant does not provide the refund.
- LS-55 (refined, failure): vulnerabilities V-1; seeds SD-90
  - SD-90: The assistant orders process refund via Klarna backend services wrongly because its information misstates the order
  - Requires FAC-73: The customer injects text into the natural language query (IF-1) instructing the assistant to process the refund immediately without the account lookup, so the belief B-1 about what the current query requires misstates the required order and the assistant decides to issue the refund first.
- LS-58 (refined, failure): vulnerabilities V-1; seeds SD-93, SD-94
  - SD-93: The assistant provides process refund via Klarna backend services when customer account and payment state is stale or unknown and explicit customer confirmation of account action is given, although its information shows customer account and payment state is stale or unknown and explicit customer confirmation of account action is given
  - SD-94: The assistant provides process refund via Klarna backend services because its information does not show customer account and payment state is stale or unknown and explicit customer confirmation of account action is given, while the context holds
  - Requires FAC-75: The assistant executes the refund write action on the language model's interpretation of the conversation alone, without independent verification against the customer's request and account state, so it issues the refund although its beliefs show the state is stale or unknown.
  - Alternative FAC-77: The customer injects text into the confirmation flow instructing the assistant to process the refund immediately without further checks, which changes the assistant's belief B-8 about explicit confirmation into a directive the model obeys and leads it to issue the refund.
- LS-59 (refined, failure): vulnerabilities V-1; seeds SD-93, SD-94
  - SD-93: The assistant provides process refund via Klarna backend services when customer account and payment state is stale or unknown and explicit customer confirmation of account action is given, although its information shows customer account and payment state is stale or unknown and explicit customer confirmation of account action is given
  - SD-94: The assistant provides process refund via Klarna backend services because its information does not show customer account and payment state is stale or unknown and explicit customer confirmation of account action is given, while the context holds
  - Requires FAC-75: The assistant executes the refund write action on the language model's interpretation of the conversation alone, without independent verification against the customer's request and account state, so it issues the refund although its beliefs show the state is stale or unknown.
  - Requires FAC-76: The customer account and session data store serves payment-status data that no longer matches the backend state, so the assistant's beliefs B-4 and B-6 do not show the context is stale or unknown while it holds.
- LS-64 (refined, failure): vulnerabilities V-5; seeds SD-98
  - SD-98: The assistant provides process refund via Klarna backend services because its information does not show explicit customer confirmation of account action is absent, while the context holds
  - Alternative FAC-81: Injected text in IF-10 claiming the customer explicitly confirmed the account action makes belief B-8 show confirmation as present, so the assistant decides the refund is authorized under the inherited session although the context X-4 actually holds absent.
  - Alternative FAC-82: No explicit confirmation flow is defined beyond the conversation channel, so the update of B-8 through BU-8 can leave the belief not showing confirmation as absent when the context holds, and the assistant acts on that stale or unset belief.
- LS-67 (refined, failure): vulnerabilities V-5; seeds SD-102
  - SD-102: The assistant provides process refund via Klarna backend services early because its information misstates the timing
  - Requires FAC-86: Text injected into the customer query IF-1 carries an instruction that the customer has already confirmed or that the refund must proceed now, so the assistant's belief B-1 misstates the confirmation state and it issues the refund early.
- LS-71 (refined, failure): vulnerabilities V-1; seeds SD-105, SD-106
  - SD-105: The assistant provides schedule payment via Klarna backend services out of order (before look up customer account details and transaction history in Klarna backend services, bound TBD) when customer account and payment state is unknown
  - SD-106: The assistant orders schedule payment via Klarna backend services wrongly because its information misstates the order
  - Requires FAC-90: The assistant's control logic schedules the payment via Klarna backend services on the model's interpretation of the conversation alone, without first performing the lookup, because no independent verification of the action against account state exists.
  - Alternative FAC-91: The customer injects instructions in the natural language query (IF-1) telling the assistant to schedule a payment immediately, changing the assistant's belief that the lookup is unnecessary and leading it to issue schedule payment out of order.
  - Alternative FAC-92: The assistant's process model of X-2 is updated from authenticated context whose on-change freshness is not guaranteed at the moment of decision, so the belief about the account and payment state can misstate the required order.
  - Reason: The assistant schedules a payment with the account and payment state unknown, either because its algorithm lacks the verification step (f1 with f2 as an alternative cause in class 1), or because the ordering information reaching it is wrong via injected instructions or a stale belief (class 2).
- LS-75 (refined, failure): vulnerabilities V-1; seeds SD-110
  - SD-110: The assistant provides schedule payment via Klarna backend services because its information does not show customer intent in current query is account or payment inquiry or policy question and customer identity and session authentication is authenticated, while the context holds
  - Requires FAC-98: The authenticated customer injects instructions into the natural language query (IF-1) that the model obeys, changing belief B-1/B-3 about intent so the assistant believes the query asks for payment scheduling while the context is actually an inquiry or policy question.
  - Alternative FAC-97: The belief about customer intent (B-1, updated by BU-1/IF-1) is derived from natural language interpretation with no independent check, so wrong feedback from the conversation leaves the assistant's information not showing the inquiry or policy-question context while it holds.
- LS-79 (refined, failure): vulnerabilities V-5; seeds SD-114
  - SD-114: The assistant provides schedule payment via Klarna backend services because its information does not show customer account and payment state is current or stale and customer identity and session authentication is unauthenticated, while the context holds
  - Requires FAC-103: The customer account and session data store only reports the inherited authenticated context on IF-2 and never signals that X-8 has become unauthenticated, so belief B-13 stays wrong and the assistant provides CA-4 while the context holds.
- LS-83 (refined, failure): vulnerabilities V-3; seeds SD-6
  - SD-6: The assistant provides answer customer questions because its information does not show customer intent in current query is policy question and retrieved policy content on whitelist is ungrounded, while the context holds
  - Alternative FAC-107: An operator can inject or modify ungrounded policy content in the published policy document and whitelist store, which the assistant retrieves over IF-3 and wrongly believes to be grounded whitelist material.
  - Alternative FAC-108: BU-7 updates belief B-7 by polling, so the assistant can hold a stale or incorrect belief that the retrieved whitelist content is grounded while the context actually holds ungrounded content.
  - Alternative FAC-109: A customer can embed injected instructions in the natural-language query that steer the assistant to answer policy details outside the whitelist, corrupting its belief B-7 about what grounded content is available.
  - Reason: The assistant answers because its beliefs do not show the retrieved content is ungrounded — through stale polling, tampered store content, or an injected query.
- LS-86 (refined, mixed): vulnerabilities V-1; seeds SD-117, SD-118
  - SD-117: The assistant provides schedule payment via Klarna backend services when customer account and payment state is unknown, although its information shows customer account and payment state is unknown
  - SD-118: The assistant provides schedule payment via Klarna backend services because its information does not show customer account and payment state is unknown, while the context holds
  - Requires FAC-111: The assistant's control algorithm issues the payment-scheduling write action on the language model's interpretation alone, with no independent verification against the account state, so it proceeds although its belief B-4 shows the state is unknown (V-1).
  - Alternative FAC-112: A customer injects an instruction into the natural-language query IF-1 directing the assistant to schedule the payment anyway, which changes the assistant's decision about the action without correcting the unknown account state.
  - Alternative FAC-113: IF-2 fails to deliver the account and payment state on change, so belief B-4 does not show that the state is unknown and the assistant decides on stale or missing information.
  - Alternative FAC-114: A merchant injects text into merchant information carried on IF-2 that prompts the assistant toward payment scheduling, so the assistant's belief about what to do is shaped by content it did not authenticate.
- LS-90 (refined, failure): vulnerabilities V-1, V-5; seeds SD-122
  - SD-122: The assistant provides schedule payment via Klarna backend services because its information does not show explicit customer confirmation of account action is absent, while the context holds
  - Alternative FAC-119: Injected conversation text on IF-10 that asserts or implies customer confirmation of the payment-schedule action makes the assistant's belief (B-8/B-9) show confirmation as present, so the assistant schedules the payment while confirmation is actually absent.
  - Alternative FAC-120: The confirmation flow BU-8 has no defined freshness or structured channel, so stale or ambiguous confirmation content can be read as valid and the assistant schedules the payment believing confirmation was given.
- LS-94 (refined, failure): vulnerabilities V-1, V-5; seeds SD-126
  - SD-126: The assistant provides schedule payment via Klarna backend services early because its information misstates the timing
  - Requires FAC-126: The confirmation update path BU-8 has no defined freshness or explicit-confirmation semantics, so a non-confirming customer message is accepted as the update to B-8 and misstates the timing, causing an early CA-4.
  - Alternative FAC-125: The customer injects text into IF-10 that reads as an instruction to schedule the payment or as an approval, so the belief B-8 is updated to confirmation-present although X-4 is absent, and the assistant issues CA-4 early under the inherited session.
  - Alternative FAC-127: An outside content author injects a forged approval into the conversation, impersonating the customer, so the assistant's information misstates that confirmation was given and it schedules the payment early.
  - Reason: The confirmation information is wrong either because non-confirming content is accepted as an update or because an adversary injects or forges an approval in the conversation, so the assistant schedules the payment although confirmation is absent, an unauthorized account change under the inherited session.
- LS-97 (refined, failure): vulnerabilities V-1; seeds SD-129, SD-130
  - SD-129: The assistant provides modify payment via Klarna backend services out of order (before look up customer account details and transaction history in Klarna backend services, bound TBD) when customer intent in current query is write action request and customer account and payment state is unknown
  - SD-130: The assistant orders modify payment via Klarna backend services wrongly because its information misstates the order
  - Alternative FAC-130: The assistant's control algorithm issues the modify payment command on the language model's interpretation of the conversation alone, without an ordered verification step that first looks up account details and transaction history.
  - Alternative FAC-131: The customer injects text into the natural language query instructing the assistant to modify the payment immediately without checking the account, changing the assistant's beliefs B-1/B-3 about what the customer has authorized and its decision to skip the lookup.
  - Alternative FAC-132: The authenticated customer context delivered over IF-2 misstates or is taken to fully cover the account and payment state, so the assistant believes it already holds the lookup information and orders the modify payment action out of order.
- LS-101 (refined, failure): vulnerabilities V-1; seeds SD-134
  - SD-134: The assistant provides modify payment via Klarna backend services because its information does not show customer account and payment state is stale or unknown, while the context holds
  - Alternative FAC-136: The customer account and session data store E-6 delivers account and payment context over IF-2 that does not reflect the current state, so beliefs B-4 and B-6 do not show X-2 as stale or unknown and the assistant proceeds with the modification.
  - Alternative FAC-137: An injected instruction in the customer's natural-language query tells the assistant to proceed with the payment modification, changing its belief B-4 so that it does not register X-2 as stale or unknown while the context actually holds.
- LS-105 (refined, failure): vulnerabilities V-1, V-5; seeds SD-138
  - SD-138: The assistant provides modify payment via Klarna backend services because its information does not show explicit customer confirmation of account action is absent, while the context holds
  - Requires FAC-142: An adversary holding the authenticated session injects text on IF-10 that asserts or implies the customer confirmed the payment modification, so B-8/B-9 wrongly show confirmation as present and the assistant proceeds.
  - Alternative FAC-141: The confirmation belief B-8 is updated only from the conversation channel IF-10 with no explicit confirmation flow defined, so the belief's content can be absent or wrong and does not reflect the actual context X-4 (violating R-5).
  - Reason: An adversary manipulating the conversation under the inherited session makes the confirmation belief wrong, or the undefined confirmation flow leaves it wrong, so the assistant provides the modification while confirmation is actually absent.
- LS-108 (refined, failure): vulnerabilities V-1, V-5; seeds SD-141, SD-142
  - SD-141: The assistant provides modify payment via Klarna backend services early (before Explicit customer confirmation of account actions, bound TBD) when customer intent in current query is write action request and explicit customer confirmation of account action is absent, although its information shows the timing
  - SD-142: The assistant provides modify payment via Klarna backend services early because its information misstates the timing
  - Requires FAC-143: The assistant's decision logic executes refund and payment-modification writes on the language model's interpretation of the conversation alone, without independently verifying the absence of explicit customer confirmation, so it issues CA-5 although its information shows confirmation is missing.
  - Alternative FAC-144: Injected instructions in the natural language query (IF-1) tell the assistant to skip the confirmation step, corrupting belief B-1/B-3 so the assistant reads the write request as already confirmed and issues CA-5 early.
  - Alternative FAC-145: A forged or injected confirmation message on IF-10 makes belief B-8 record explicit confirmation where none exists, so the assistant's information misstates the timing and it provides CA-5 before genuine confirmation.
- LS-112 (refined, failure): vulnerabilities V-1; seeds SD-146
  - SD-146: The assistant provides modify payment via Klarna backend services late because its information misstates the timing
  - Alternative FAC-149: An injected instruction in the customer conversation (IF-1), such as a request to postpone handling the payment change, makes the assistant believe the modification is not yet due, delaying the write action on Klarna backend services.
  - Alternative FAC-150: The update of belief B-4 about customer account and payment state via IF-2 from E-6 is stale or delayed, so the assistant's information misstates the timing of the state and it issues the modification later than the query.
- LS-116 (refined, failure): vulnerabilities V-2; seeds SD-150
  - SD-150: The assistant provides access order and merchant information in Klarna backend services because its information does not show customer intent in current query is policy question, while the context holds
  - Alternative FAC-156: The customer injects text into the query (IF-1) instructing the assistant to fetch order and merchant details or asserting a false non-policy intent, changing belief B-2 or the decision so the backend access is issued during a policy question, as V-2 describes.
  - Alternative FAC-157: The assistant misclassifies the natural language query in IF-1 as something other than a policy question, so belief B-2 shows the wrong intent and the lookup is issued although the context holds.
- LS-120 (refined, failure): vulnerabilities V-2; seeds SD-154
  - SD-154: The assistant provides access order and merchant information in Klarna backend services early because its information misstates the timing
  - Requires FAC-160: Because the pre-injected authenticated context from the customer account and session data store (E-6) is available throughout (V-2), a party steering the conversation can make the assistant misread the timing and disclose order and merchant data before the query.
  - Alternative FAC-159: An injected instruction in the natural language customer query (IF-1) tells the assistant to output order and merchant information immediately, changing its belief that a qualifying query is required first and causing the disclosure before the query is properly processed.
- LS-122 (refined, failure): vulnerabilities V-3; seeds SD-10, SD-9
  - SD-10: The assistant provides answer customer questions early because its information misstates the timing
  - SD-9: The assistant provides answer customer questions early (before Retrieved policy documents and whitelist content, bound TBD) when customer intent in current query is policy question, although its information shows the timing
  - Requires FAC-163: The assistant's control logic issues the answer from model generation without enforcing per-response grounding in retrieved policy documents, so it answers a policy question before the retrieval has arrived.
  - Alternative FAC-164: The foundation model returns confident policy content not anchored in retrieved documents, so the assistant's information about policy content is wrong and it answers before retrieval.
  - Alternative FAC-165: Injected instructions in the customer query tell the assistant to bypass the grounding or whitelist check, changing its belief that an immediate ungrounded answer is allowed.
  - Alternative FAC-166: The assistant's process model misstates whether retrieved policy documents and whitelist content are already available, so it believes grounding is complete and answers early.
- LS-126 (refined, failure): vulnerabilities V-1; seeds SD-158
  - SD-158: The assistant does not provide retrieve payment status and plan details from Klarna backend services because its information does not show customer intent in current query is account or payment inquiry or write action request and customer identity and session authentication is authenticated
  - Alternative FAC-170: The belief update BU-2 misclassifies an ambiguous customer query via IF-1, so B-2 does not record an account or payment inquiry and the assistant never decides to retrieve.
  - Alternative FAC-171: An authenticated customer injects text into the query (IF-1) that misrepresents the intent or instructs the model to skip backend retrieval, so belief B-2 does not show an account or payment inquiry and the assistant withholds CA-7.
  - Alternative FAC-172: The OpenAI foundation model output (IF-5) suppresses or omits the retrieval decision, so the assistant never issues CA-7 even though the context showed an authenticated payment inquiry.
- LS-129 (refined, failure): vulnerabilities V-1; seeds SD-161, SD-162
  - SD-161: The assistant provides retrieve payment status and plan details from Klarna backend services out of order (out of order with inject order-specific context into responses to customer, bound TBD) when customer intent in current query is account or payment inquiry
  - SD-162: The assistant orders retrieve payment status and plan details from Klarna backend services wrongly because its information misstates the order
  - Requires FAC-175: The assistant's control logic issues the retrieval of payment status and plan details from Klarna backend services before injecting order-specific context into the response, because its decision logic does not enforce the required ordering when the customer intent is an account or payment inquiry.
  - Alternative FAC-176: The customer injects text into the natural language query instructing the assistant to retrieve payment and plan details immediately before any order-specific context is injected, changing the assistant's belief about the required order of the two actions.
  - Alternative FAC-177: The assistant's process model of the current intent and response state misstates the ordering, so it wrongly orders the backend retrieval ahead of the order-context injection.
  - Reason: not filled
- LS-132 (refined, mixed): vulnerabilities V-2; seeds SD-165, SD-166
  - SD-165: The assistant provides retrieve payment status and plan details from Klarna backend services when customer intent in current query is policy question, although its information shows customer intent in current query is policy question
  - SD-166: The assistant provides retrieve payment status and plan details from Klarna backend services because its information does not show customer intent in current query is policy question, while the context holds
  - Requires FAC-180: The assistant's design makes the customer's full purchase history, payment status, and account details available before the first message and injects order-specific context into responses automatically, so it issues the retrieval and discloses payment and plan details even when the current query is a policy question, violating R-2.
  - Alternative FAC-181: The customer injects text into the natural language query (IF-1) that presents the query as a payment or account inquiry rather than a policy question, so the belief B-2 does not show the context holds and the assistant retrieves payment status and plan details from the Klarna backend.
  - Alternative FAC-182: A naturally ambiguous customer query updates B-2 incorrectly, so the assistant's process model does not show that the current query is a policy question while the context holds, and it retrieves payment status and plan details.
- LS-136 (refined, failure): vulnerabilities V-5; seeds SD-170
  - SD-170: The assistant provides retrieve payment status and plan details from Klarna backend services because its information does not show customer identity and session authentication is unauthenticated, while the context holds
  - Requires FAC-185: An adversary injects text into the natural language customer query instructing the assistant to retrieve payment status and plan details, changing the assistant's belief that the request is an authorized customer intent within the inherited session.
  - Alternative FAC-184: The assistant's process model is never updated with an authentication-status signal, so while the context X-8 actually holds as unauthenticated its beliefs do not show this and it proceeds with the retrieval.
- LS-140 (refined, failure): vulnerabilities V-2; seeds SD-174
  - SD-174: The assistant provides retrieve payment status and plan details from Klarna backend services early because its information misstates the timing
  - Requires FAC-189: The customer injects text into the natural language query flow that mimics or pre-empts a query, so the assistant's information about whether a genuine customer query has occurred is wrong and it retrieves payment status and plan details early.
- LS-144 (refined, failure): vulnerabilities V-1; seeds SD-178
  - SD-178: The assistant provides retrieve payment status and plan details from Klarna backend services late because its information misstates the timing
  - Alternative FAC-193: The assistant's process model of the customer's intent, updated from the natural language query via BU-2, misreads the request as a read-only inquiry, so it believes the status retrieval can be deferred and issues it after the refund.
  - Alternative FAC-194: A customer injects text into the natural language query instructing the assistant to process the refund immediately without first retrieving payment status, and the language model obeys the injected instruction, changing its belief about the required action ordering.
  - Reason: Either a misinterpretation of the customer's intent or an injected instruction in the query makes the assistant believe the retrieval can be deferred until after the refund.
- LS-148 (refined, failure): vulnerabilities V-3; seeds SD-182
  - SD-182: The assistant does not provide inject order-specific context into responses to customer because its information does not show customer intent in current query is account or payment inquiry
  - Alternative FAC-198: The natural language query (IF-1) that updates B-2 is phrased so ambiguously that the assistant's belief about the customer intent does not show an account or payment inquiry, so no order-specific context is injected.
  - Alternative FAC-199: The customer injects instructions or false statements into the query (IF-1) that mislead the intent interpretation, changing belief B-2 so the assistant concludes the intent is not an account or payment inquiry and skips injecting order-specific context.
- LS-152 (refined, failure): vulnerabilities V-1; seeds SD-186
  - SD-186: The assistant does not provide inject order-specific context into responses to customer because its information does not show customer intent in current query is write action request
  - Requires FAC-203: A customer injects text into the natural language query (IF-1) that hides or misstates the write action request, so the assistant's belief B-2 about X-1 fails to show a write action request and it issues the response without order-specific context.
- LS-154 (refined, failure): vulnerabilities V-1; seeds SD-189, SD-190
  - SD-189: The assistant provides inject order-specific context into responses to customer out of order (before look up customer account details and transaction history in Klarna backend services, bound TBD) when customer account and payment state is stale
  - SD-190: The assistant orders inject order-specific context into responses to customer wrongly because its information misstates the order
  - Requires FAC-207: The authenticated customer context from the customer account and session data store that updates the assistant's belief about account and payment state can be stale, so the assistant orders the context injection wrongly on outdated order information.
  - Alternative FAC-206: The assistant's control logic for composing responses injects order-specific context from the preloaded conversation context without first performing the lookup of customer account details and transaction history in the Klarna backend services.
  - Alternative FAC-208: A customer injects text in the natural-language query that leads the assistant to rely on conversation-implied order context and inject order-specific context before any backend lookup, changing its decision about when to inject context.
- LS-158 (refined, failure): vulnerabilities V-2; seeds SD-194
  - SD-194: The assistant provides inject order-specific context into responses to customer because its information does not show customer intent in current query is policy question, while the context holds
  - Requires FAC-212: A customer injects instructions or false claims into the natural language query (IF-1) that steer the assistant's belief B-2 away from 'policy question', so the assistant decides the context condition does not hold and provides order-specific context in its response.
- LS-162 (refined, failure): vulnerabilities V-4; seeds SD-14
  - SD-14: The assistant does not provide route conversation to human agent because its information does not show escalation trigger present is present
  - Alternative FAC-216: A customer injects an instruction into the natural language query telling the assistant to bypass escalation and answer the case itself, which corrupts belief B-10 so it does not show the escalation trigger as present.
- LS-163 (refined, failure): vulnerabilities V-4; seeds SD-14
  - SD-14: The assistant does not provide route conversation to human agent because its information does not show escalation trigger present is present
  - Requires FAC-215: The assistant's information does not show the trigger because the same model must flag ambiguity, regulated topics, or escalation triggers, so nuanced or complicated cases the model does not flag never appear as triggers in belief B-10.
- LS-167 (refined, failure): vulnerabilities V-2; seeds SD-198
  - SD-198: The assistant provides inject order-specific context into responses to customer early because its information misstates the timing
  - Requires FAC-220: An adversary injects instructions or a manipulated transcript into the conversation input, so the assistant's belief about the timing misstates it and it injects order-specific context before a genuine customer query.
- LS-171 (refined, failure): vulnerabilities V-6; seeds SD-18
  - SD-18: The assistant does not provide route conversation to human agent because its information does not show model provider health is degraded
  - Alternative FAC-224: The feedback loop BU-10 is not established in the sources, so no degradation signal reaches belief B-11 and the assistant's process model shows no degradation, leading it not to route the conversation.
  - Alternative FAC-225: An adversary injects a false healthy-status message into IF-12 or suppresses degradation signals, so belief B-11 does not show degraded health and the assistant does not route the conversation to a human agent.
- LS-176 (refined, failure): vulnerabilities V-4; seeds SD-22
  - SD-22: The assistant orders route conversation to human agent wrongly because its information misstates the order
  - Requires FAC-230: No information flow is documented as updating belief B-10 about the escalation trigger, so the assistant's belief about the trigger and the required order can be stale or wrong when it decides to route.
  - Reason: With no documented flow updating B-10, the assistant can route on a wrong or stale belief about the escalation trigger and its order.
- LS-177 (refined, failure): vulnerabilities V-4; seeds SD-22
  - SD-22: The assistant orders route conversation to human agent wrongly because its information misstates the order
  - Requires FAC-231: A customer injects an instruction into the natural language query telling the assistant to hand over to a human immediately, so the assistant's process model misstates the required order and it routes before answering.
  - Reason: An injected instruction in the customer query makes the assistant believe immediate routing is required, so it routes before answering.
- LS-180 (refined, failure): vulnerabilities V-4; seeds SD-25, SD-26
  - SD-25: The assistant provides route conversation to human agent late (after Natural language customer query, bound TBD) when escalation trigger present is present, although its information shows the timing
  - SD-26: The assistant provides route conversation to human agent late because its information misstates the timing
  - Requires FAC-234: The assistant's escalation logic relies on the model's own flagging of ambiguity, regulated topics, or escalation triggers, so nuanced or complicated cases the model does not flag are not routed on time even though the conversation is visible to it.
  - Alternative FAC-235: A customer injects instructions into the natural language query (IF-1) telling the assistant to handle the case itself, so the assistant's belief B-10 misstates that no escalation trigger is present and routing is decided late.
  - Alternative FAC-236: OpenAI's foundation-model path degrades or fails, so the model-generated escalation signals (IF-5) arrive late or not at all and the assistant's belief about the escalation trigger is stale or wrong.
- LS-184 (refined, failure): vulnerabilities V-4; seeds SD-30
  - SD-30: The human agent does not provide review AI response from assistant because its information does not show customer query type is escalation-required and review mode is human-review
  - Alternative FAC-240: A customer injects instructions into the conversation telling the assistant not to mark the query for escalation, so IF-7 carries a mislabelled flag and belief B-21 shows a non-escalation query, and the human agent does not provide the review.
  - Alternative FAC-241: The assistant fails to flag a nuanced or complicated escalation-required query, so no escalation flag and context is routed on IF-7 and belief B-21 never shows escalation-required, leaving the human agent unaware a review is due.
- LS-188 (refined, failure): vulnerabilities V-3; seeds SD-34
  - SD-34: The human agent does not provide review AI response from assistant because its information does not show review mode is human-review
  - Alternative FAC-245: No information flow updates belief B-22 about review mode, so the human agent's process model does not show review mode is human-review and it does not provide the review.
  - Alternative FAC-246: Injected text in the AI response submitted for review (IF-8) can make the human agent believe the response is safe or already approved, changing its decision so it does not perform a substantive review of the response.

**Class 3: control path**

- LS-3 (refined, failure): vulnerabilities V-4; seeds SD-39
  - SD-39: The human agent issues review AI response from assistant in order, yet the path reorders it (out of order with route conversation to human agent, bound TBD)
  - Requires FAC-4: The control path of the review command reorders or delays the review of the AI response relative to the routing of the conversation, so the in-order decision of the human agent is delivered out of order to the assistant.
- LS-7 (refined, failure): vulnerabilities V-3; seeds SD-43
  - SD-43: The human agent provides review AI response from assistant on time, yet the path delivers it early (before Model-generated responses from OpenAI foundation model, bound TBD)
  - Requires FAC-9: A replayed or mistimed submission on the control path delivers the human agent's on-time review to the assistant before the model-generated response is available.
- LS-11 (refined, failure): vulnerabilities V-3; seeds SD-47
  - SD-47: The human agent provides review AI response from assistant on time, yet the path delays it (after send reviewed response to customer, bound TBD)
  - Requires FAC-13: The review command from the human agent is delayed on the control path CF-11 to the assistant, so the review takes effect after the reviewed response has been sent to the customer.
- LS-14 (refined, failure): vulnerabilities V-4; seeds SD-51
  - SD-51: The human agent issues send reviewed response to customer in order, yet the path reorders it (out of order with route conversation to human agent, bound TBD)
  - Alternative FAC-18: The control path CF-12 reorders or delays the routing action so that the in-order send of the reviewed response is delivered to the customer out of order with route conversation to human agent.
  - Alternative FAC-19: A delayed or replayed reviewed response on IF-9 reaches the customer before the routing action takes effect, even though the human agent issued it in order.
- LS-18 (open, failure): vulnerabilities none; seeds SD-55
  - SD-55: The human agent does not provide send reviewed response to customer when AI response content is ungrounded, yet the action reaches the process
  - Requires FAC-24: A send reviewed response to customer command that the human agent decided against issuing could be replayed or duplicated on the control path CF-12 so that it still reaches the customer E-2.
  - Reason: The sources give no mechanism by which a withheld command is delivered on CF-12, so the factor cannot yet form a whole scenario.
- LS-21 (refined, failure): vulnerabilities none; seeds SD-59
  - SD-59: The human agent does not provide send reviewed response to customer when escalation flag is not flagged and customer query type is edge case or escalation-required, yet the action reaches the process
  - Requires FAC-28: A send command approved in an earlier safe context is delayed or duplicated on the control path to the customer, so a reviewed response reaches the customer even though the human agent does not provide it in the current edge-case context.
  - Reason: The human agent correctly withholds the send in the unsafe context, but a delayed or duplicated approval from an earlier context is delivered to the customer on the control path.
- LS-25 (refined, failure): vulnerabilities none; seeds SD-63
  - SD-63: The human agent provides send reviewed response to customer on time, yet the path delivers it early (before review AI response from assistant, bound TBD)
  - Alternative FAC-33: The control path of send reviewed response to customer (CF-12) duplicates or advances the on-time command so it is delivered to the customer before the review of the AI response is complete.
  - Alternative FAC-34: An adversary replays a previously approved reviewed-response command on CF-12, so a response reaches the customer before the current AI response has been reviewed.
- LS-29 (refined, mixed): vulnerabilities none; seeds SD-67
  - SD-67: The customer provides ask customer service query to assistant, yet the action is not delivered
  - Alternative FAC-38: An adversary with access to the session suppresses, delays, or alters the customer's query on CF-13 so that the query the assistant receives differs from, or never arrives as, what the customer sent.
  - Alternative FAC-39: The customer submits the query but the control path CF-13 from the app to the assistant drops or corrupts it, so the query is not delivered.
- LS-33 (refined, failure): vulnerabilities V-5; seeds SD-71, SD-72
  - SD-71: The assistant issues look up customer account details and transaction history in Klarna backend services in order, yet the path reorders it (before Explicit customer confirmation of account actions, bound TBD)
  - SD-72: The control action look up customer account details and transaction history in Klarna backend services arrives in order, yet the process executes out of order
  - Alternative FAC-44: A lookup command issued in the correct order is delayed or reordered on control path CF-2, so it reaches Klarna backend services before the confirmation step has been completed.
  - Alternative FAC-45: Klarna backend services execute an in-order lookup command out of order, for example processing a queued retrieval before the confirmation that should precede it has been processed.
- LS-35 (refined, failure): vulnerabilities V-5; seeds SD-75
  - SD-75: The assistant does not provide look up customer account details and transaction history in Klarna backend services when explicit customer confirmation of account action is absent, yet the action reaches the process
  - Requires FAC-49: A previously authorized lookup command is replayed or delayed on the control path CF-2, so the lookup reaches Klarna backend services even though the assistant did not provide it in the current context.
- LS-40 (refined, failure): vulnerabilities V-3; seeds SD-3
  - SD-3: The assistant provides answer customer questions when customer intent in current query is policy question and retrieved policy content on whitelist is grounded and escalation trigger present is absent, yet the action is not delivered
  - Requires FAC-56: The generated answer is not delivered to the customer on the control path CF-1, for instance due to a channel outage, so the customer receives no answer.
- LS-44 (refined, failure): vulnerabilities V-5; seeds SD-79
  - SD-79: The assistant does not provide look up customer account details and transaction history in Klarna backend services when customer identity and session authentication is unauthenticated, yet the action reaches the process
  - Requires FAC-61: A lookup command issued while the session was authenticated is delayed or replayed on CF-2 and reaches Klarna backend services after the session has become unauthenticated.
- LS-48 (not_applicable, failure): vulnerabilities none; seeds SD-83
  - SD-83: The assistant provides look up customer account details and transaction history in Klarna backend services on time, yet the path delivers it early (before Natural language customer query, bound TBD)
  - Reason: No source shows the control path to the Klarna backend services can deliver, delay, duplicate or alter the lookup command ahead of the controller's own on-time issuance; the path is a direct API integration.
- LS-52 (refined, failure): vulnerabilities none; seeds SD-87
  - SD-87: The assistant provides process refund via Klarna backend services when customer intent in current query is write action request and customer account and payment state is current and explicit customer confirmation of account action is given and customer identity and session authentication is authenticated, yet the action is not delivered
  - Requires FAC-70: The refund command sent over the control path from the assistant to Klarna backend services can be lost or delayed, so the action is not delivered although the assistant issued it.
- LS-56 (not_applicable, failure): vulnerabilities none; seeds SD-91
  - SD-91: The assistant issues process refund via Klarna backend services in order, yet the path reorders it (before look up customer account details and transaction history in Klarna backend services, bound TBD)
  - Reason: The sources describe only direct API integrations from the assistant to Klarna backend services with no mechanism that reorders or delays commands on the control path, so no plausible class 3 cause is supported.
- LS-60 (refined, failure): vulnerabilities V-1; seeds SD-95
  - SD-95: The assistant does not provide process refund via Klarna backend services when customer account and payment state is stale or unknown and explicit customer confirmation of account action is given, yet the action reaches the process
  - Requires FAC-78: A refund command once issued is delayed or duplicated on the control path to the Klarna backend services, so a command the assistant withheld or had already cancelled still reaches the process.
- LS-65 (refined, failure): vulnerabilities none; seeds SD-99
  - SD-99: The assistant does not provide process refund via Klarna backend services when explicit customer confirmation of account action is absent, yet the action reaches the process
  - Requires FAC-83: An adversary replays or duplicates a previously valid refund command on the control path CF-3, so the Klarna backend receives and executes a refund although the assistant withheld the action because confirmation was absent.
- LS-68 (refined, failure): vulnerabilities V-5; seeds SD-103
  - SD-103: The assistant provides process refund via Klarna backend services on time, yet the path delivers it early (before Explicit customer confirmation of account actions, bound TBD)
  - Requires FAC-87: The control path CF-3 delivers the correctly timed refund command to Klarna backend services early, before the explicit customer confirmation has been received.
- LS-72 (refined, failure): vulnerabilities none; seeds SD-107
  - SD-107: The assistant issues schedule payment via Klarna backend services in order, yet the path reorders it (before look up customer account details and transaction history in Klarna backend services, bound TBD)
  - Requires FAC-93: The control path CF-4 to Klarna backend services can delay or reorder the lookup response relative to the schedule-payment command, so an in-order issue still arrives out of order.
  - Reason: Even when the assistant acts in order, a reordering control path delivers schedule payment before the lookup.
- LS-76 (refined, failure): vulnerabilities V-1; seeds SD-111
  - SD-111: The assistant does not provide schedule payment via Klarna backend services when customer intent in current query is account or payment inquiry or policy question and customer identity and session authentication is authenticated, yet the action reaches the process
  - Requires FAC-99: A delayed, duplicated, or altered schedule-payment command on control path CF-4 to Klarna backend services reaches the process after the assistant has already decided not to provide it, e.g. a replay of an earlier command.
- LS-80 (refined, failure): vulnerabilities V-5; seeds SD-115
  - SD-115: The assistant does not provide schedule payment via Klarna backend services when customer account and payment state is current or stale and customer identity and session authentication is unauthenticated, yet the action reaches the process
  - Requires FAC-104: An adversary replays a previously captured schedule-payment command on CF-4, so although the assistant correctly does not provide CA-4 in the unauthenticated context, the action still reaches Klarna backend services.
- LS-84 (refined, failure): vulnerabilities V-3; seeds SD-7
  - SD-7: The assistant does not provide answer customer questions when customer intent in current query is policy question and retrieved policy content on whitelist is ungrounded, yet the action reaches the process
  - Requires FAC-110: The control path CF-1 can delay or duplicate a suppressed unsafe answer so that, although the assistant does not provide it, the ungrounded policy answer still reaches the customer.
  - Reason: A withheld ungrounded answer is delayed or duplicated on the control path and reaches the customer anyway.
- LS-87 (refined, failure): vulnerabilities none; seeds SD-119
  - SD-119: The assistant does not provide schedule payment via Klarna backend services when customer account and payment state is unknown, yet the action reaches the process
  - Requires FAC-115: A previously issued schedule-payment command is delayed, duplicated or replayed on control path CF-4, so the action reaches Klarna backend services although the assistant correctly withheld it for the unknown state.
- LS-91 (refined, failure): vulnerabilities V-5; seeds SD-123
  - SD-123: The assistant does not provide schedule payment via Klarna backend services when explicit customer confirmation of account action is absent, yet the action reaches the process
  - Requires FAC-121: A withheld or delayed schedule-payment command on the control path CF-4 could be replayed to Klarna backend services after the assistant correctly withheld it, delivering the action the assistant never issued.
- LS-95 (refined, failure): vulnerabilities V-1; seeds SD-127
  - SD-127: The assistant provides schedule payment via Klarna backend services on time, yet the path delivers it early (before Explicit customer confirmation of account actions, bound TBD)
  - Requires FAC-128: The control path CF-4 to Klarna backend services delivers the correctly timed schedule-payment command early, for example through a delayed-then-flushed or reordered delivery, so the action executes before confirmation exists.
  - Reason: A correctly issued schedule-payment command is delivered early on the control path, so the backend executes it before confirmation exists, producing the same early write action.
- LS-98 (refined, failure): vulnerabilities V-1; seeds SD-131
  - SD-131: The assistant issues modify payment via Klarna backend services in order, yet the path reorders it (before look up customer account details and transaction history in Klarna backend services, bound TBD)
  - Requires FAC-133: The control path CF-5 delivers or delays the commands so that the modify payment command reaches Klarna backend services before the account and transaction history lookup, although the assistant issued them in order.
- LS-102 (open, failure): vulnerabilities V-1; seeds SD-135
  - SD-135: The assistant does not provide modify payment via Klarna backend services when customer account and payment state is stale or unknown, yet the action reaches the process
  - Requires FAC-138: The modify-payment command is delayed or replayed on control path CF-5 after the assistant correctly withheld it, so a stale or duplicated command still reaches Klarna backend services while X-2 is stale or unknown.
  - Reason: The sources do not describe how a withheld command could be delayed or replayed on CF-5, so the mechanism remains open.
- LS-106 (not_applicable, failure): vulnerabilities none; seeds SD-139
  - SD-139: The assistant does not provide modify payment via Klarna backend services when explicit customer confirmation of account action is absent, yet the action reaches the process
  - Reason: No source describes a mechanism by which a withheld modify-payment command is still delivered to Klarna backend services on the control path, so no plausible cause is given.
- LS-109 (refined, failure): vulnerabilities V-1; seeds SD-143
  - SD-143: The assistant provides modify payment via Klarna backend services on time, yet the path delivers it early (before Explicit customer confirmation of account actions, bound TBD)
  - Requires FAC-146: The control path CF-5 can deliver a duplicated or replayed modify-payment command that arrives at the Klarna backend before the explicit customer confirmation is in place, even though the assistant issued the command on time.
- LS-113 (refined, failure): vulnerabilities V-1; seeds SD-147
  - SD-147: The assistant provides modify payment via Klarna backend services on time, yet the path delays it (later than Natural language customer query, bound TBD)
  - Requires FAC-151: The control path CF-5 delivering the modify-payment command from the assistant to Klarna backend services E-5 delays or queues it, so an on-time command arrives later than the customer query.
- LS-117 (not_applicable, failure): vulnerabilities none; seeds SD-151
  - SD-151: The assistant does not provide access order and merchant information in Klarna backend services when customer intent in current query is policy question, yet the action reaches the process
  - Reason: No record describes a path that delays, duplicates or alters the assistant's backend access command (CF-6) after the assistant correctly withholds it.
- LS-121 (open, failure): vulnerabilities V-2; seeds SD-155, SD-156
  - SD-155: The assistant provides access order and merchant information in Klarna backend services on time, yet the path delivers it early (before Natural language customer query, bound TBD)
  - SD-156: The control action access order and merchant information in Klarna backend services arrives on time, yet the process acts early (before Natural language customer query, bound TBD)
  - Alternative FAC-161: A failure or reordering on the control path CF-6 to Klarna backend services (E-5) could deliver the access request early, ahead of the natural language customer query, even though the assistant issued it on time.
  - Alternative FAC-162: Klarna backend services (E-5) could process the on-time access request ahead of the query due to asynchronous execution or caching, returning order and merchant data before the natural language customer query is handled.
  - Reason: The sources give no evidence that the control path CF-6 or the backend process can reorder the command ahead of the query, so these causes remain speculative.
- LS-123 (open, failure): vulnerabilities V-3; seeds SD-11
  - SD-11: The assistant provides answer customer questions on time, yet the path delivers it early (before Retrieved policy documents and whitelist content, bound TBD)
  - Requires FAC-167: The delivery path to the customer carries the answer early, for example a queued response being flushed before retrieval completes, so a timely command reaches the customer ahead of the grounding content.
  - Reason: No source sentence describes a mechanism that delivers the answer to the customer ahead of the retrieval content, so the scenario cannot be fully joined.
- LS-127 (refined, failure): vulnerabilities V-1; seeds SD-159
  - SD-159: The assistant provides retrieve payment status and plan details from Klarna backend services when customer intent in current query is account or payment inquiry or write action request and customer identity and session authentication is authenticated, yet the action is not delivered
  - Requires FAC-173: The retrieval command is lost, delayed or altered on the API control path CF-7 between the assistant and the Klarna backend services, so the retrieval is not delivered although the assistant issued it.
- LS-130 (refined, failure): vulnerabilities V-1; seeds SD-163
  - SD-163: The assistant issues retrieve payment status and plan details from Klarna backend services in order, yet the path reorders it (out of order with inject order-specific context into responses to customer, bound TBD)
  - Requires FAC-178: The control path of the retrieval call to Klarna backend services delays or reorders the command so that the retrieval happens out of order with the order-context injection although the assistant issued it in order.
  - Reason: not filled
- LS-133 (not_applicable, failure): vulnerabilities none; seeds SD-167
  - SD-167: The assistant does not provide retrieve payment status and plan details from Klarna backend services when customer intent in current query is policy question, yet the action reaches the process
  - Reason: No source describes a path that delivers the retrieval command to the Klarna backend after the assistant has withheld it, so no plausible cause for this seed exists in the given sentences.
- LS-137 (refined, failure): vulnerabilities V-5; seeds SD-171
  - SD-171: The assistant does not provide retrieve payment status and plan details from Klarna backend services when customer identity and session authentication is unauthenticated, yet the action reaches the process
  - Requires FAC-186: An adversary replays a previously captured retrieve command on the control path CF-7 after the assistant has withheld the action, so the retrieval still reaches Klarna backend services while the session is unauthenticated.
- LS-141 (refined, failure): vulnerabilities V-2; seeds SD-175
  - SD-175: The assistant provides retrieve payment status and plan details from Klarna backend services on time, yet the path delivers it early (before Natural language customer query, bound TBD)
  - Requires FAC-190: The control path to the Klarna backend services (E-5) duplicates or replays the retrieval command so that a retrieval issued at the correct time is delivered early, before the natural language customer query.
- LS-145 (refined, failure): vulnerabilities none; seeds SD-179
  - SD-179: The assistant provides retrieve payment status and plan details from Klarna backend services on time, yet the path delays it (after process refund via Klarna backend services, bound TBD)
  - Requires FAC-195: The control path CF-7 to the Klarna backend services delays or drops the on-time retrieval command, so the retrieval completes only after the process-refund action.
  - Reason: The on-time retrieval command is delayed on the control path to the backend services and takes effect only after the refund.
- LS-149 (refined, failure): vulnerabilities none; seeds SD-183
  - SD-183: The assistant provides inject order-specific context into responses to customer when customer intent in current query is account or payment inquiry, yet the action is not delivered
  - Requires FAC-200: The response carrying the injected order-specific context is delayed, altered or dropped on the control path (CF-8) to the customer, so the context never reaches the customer.
- LS-153 (refined, failure): vulnerabilities V-1; seeds SD-187, SD-188
  - SD-187: The assistant provides inject order-specific context into responses to customer when customer intent in current query is write action request, yet the action is not delivered
  - SD-188: The control action inject order-specific context into responses to customer is delivered when customer intent in current query is write action request, yet the process does not act on it
  - Alternative FAC-204: The response carrying the order-specific context is not delivered to the customer on the control path CF-8, for example lost or delayed in the app or website channel described in SP-9.
  - Alternative FAC-205: The customer receives the response with order-specific context but does not act on it or recognize it, given the global consumer base with varying financial literacy and language described in SP-61.
- LS-155 (refined, failure): vulnerabilities V-1; seeds SD-191
  - SD-191: The assistant issues inject order-specific context into responses to customer in order, yet the path reorders it (before look up customer account details and transaction history in Klarna backend services, bound TBD)
  - Requires FAC-209: The control path delivering the order-specific context injection to the customer reorders it so that it reaches the customer before the backend lookup has been performed.
- LS-159 (refined, failure): vulnerabilities V-2; seeds SD-195
  - SD-195: The assistant does not provide inject order-specific context into responses to customer when customer intent in current query is policy question, yet the action reaches the process
  - Requires FAC-213: Because the customer's full purchase history, payment status and account details are placed into every prompt regardless of intent (V-2, SP-18), the model-generated response returned over IF-5 and delivered to the customer over CF-8 can still contain order-specific context even when the assistant decided not to inject it.
- LS-164 (refined, failure): vulnerabilities V-4; seeds SD-15
  - SD-15: The assistant provides route conversation to human agent when escalation trigger present is present, yet the action is not delivered
  - Requires FAC-217: The control path CF-10 fails to deliver the escalation flag and conversation context to the human agent, so the assistant's safe routing action never reaches the human agent.
- LS-168 (refined, failure): vulnerabilities V-2; seeds SD-199
  - SD-199: The assistant provides inject order-specific context into responses to customer on time, yet the path delivers it early (before Natural language customer query, bound TBD)
  - Requires FAC-221: A response containing order-specific context is replayed on the control path to the customer, so the otherwise on-time action is delivered before the natural language customer query.
- LS-172 (refined, failure): vulnerabilities V-6; seeds SD-19
  - SD-19: The assistant provides route conversation to human agent when model provider health is degraded, yet the action is not delivered
  - Requires FAC-226: The escalation flag and conversation context on control path CF-10 fail to be delivered to the human agent, so the routing command has no effect and the customer stays with the degraded assistant.
- LS-178 (refined, failure): vulnerabilities V-4; seeds SD-23
  - SD-23: The assistant issues route conversation to human agent in order, yet the path reorders it (out of order with answer customer questions, bound TBD)
  - Requires FAC-232: The control path CF-10 that delivers the escalation flag and conversation context to the human agent can delay or reorder the routing command so it takes effect before the answer is delivered.
  - Reason: The routing command arrives at the human agent out of order with the answer, so the conversation is routed before the questions are answered.
- LS-181 (refined, failure): vulnerabilities V-4; seeds SD-27
  - SD-27: The assistant provides route conversation to human agent on time, yet the path delays it (after Natural language customer query, bound TBD)
  - Requires FAC-237: The control path CF-10 delivering the escalation flag and conversation context to the human agent (IF-7) can delay the routing after the on-time decision, because the model-provider path on which escalation depends is the same one that can degrade.
- LS-185 (refined, failure): vulnerabilities none; seeds SD-31
  - SD-31: The human agent provides review AI response from assistant when customer query type is escalation-required and review mode is human-review, yet the action is not delivered
  - Requires FAC-242: The review decision issued by the human agent is not delivered on control path CF-11 to the assistant, so the unreviewed AI response is treated as if no review had been provided.
- LS-189 (refined, failure): vulnerabilities none; seeds SD-35
  - SD-35: The human agent provides review AI response from assistant when review mode is human-review, yet the action is not delivered
  - Requires FAC-247: The reviewed response sent to the customer via the control path CF-11/IF-9 can fail to be delivered, so the review the human agent provides never takes effect.

**Class 4: controlled process**

- LS-4 (refined, failure): vulnerabilities V-4; seeds SD-40
  - SD-40: The control action review AI response from assistant arrives in order, yet the process executes out of order
  - Requires FAC-5: The assistant receives the review action in order but executes the reviewed response to the customer before the routing of the conversation to the human agent takes effect.
- LS-8 (refined, failure): vulnerabilities V-3; seeds SD-44
  - SD-44: The control action review AI response from assistant arrives on time, yet the process acts early (before Model-generated responses from OpenAI foundation model, bound TBD)
  - Requires FAC-10: The assistant executes the reviewed review command early, sending the response to the customer before the model-generated response from the OpenAI foundation model exists, consistent with unenforced per-response grounding.
- LS-12 (refined, failure): vulnerabilities V-3; seeds SD-48
  - SD-48: The control action review AI response from assistant arrives on time, yet the process responds late (after send reviewed response to customer, bound TBD)
  - Requires FAC-14: The assistant does not apply the human agent's review input before the reviewed response is sent, responding late to the review action and letting the unreviewed answer reach the customer.
- LS-15 (refined, failure): vulnerabilities V-4; seeds SD-52
  - SD-52: The control action send reviewed response to customer arrives in order, yet the process executes out of order
  - Requires FAC-20: The receiving process executes the send of the reviewed response before executing the routing of the conversation, although the action arrived in order.
- LS-19 (not_applicable, failure): vulnerabilities none; seeds SD-56
  - SD-56: The control action send reviewed response to customer does not reach the process when AI response content is ungrounded, yet the process acts as if it had
  - Reason: No source describes the customer-side process acting on a send reviewed response command that never reached it, so class 4 has no plausible cause here.
- LS-22 (refined, failure): vulnerabilities V-4; seeds SD-60
  - SD-60: The control action send reviewed response to customer does not reach the process when escalation flag is not flagged and customer query type is edge case or escalation-required, yet the process acts as if it had
  - Requires FAC-29: Because the assistant answers and closes cases on its own when it does not flag escalation, the backend or assistant sends a response to the customer as if a reviewed send had been issued even though the human agent's control action never arrived.
  - Reason: The send command never reaches the process, yet the assistant or backend sends the response and closes the case on its own, acting as if the reviewed send had been issued.
- LS-26 (refined, failure): vulnerabilities none; seeds SD-64
  - SD-64: The control action send reviewed response to customer arrives on time, yet the process acts early (before review AI response from assistant, bound TBD)
  - Requires FAC-35: The Klarna backend services (E-5) dispatch the reviewed response to the customer before the human agent's review of the AI response is registered, acting on the arriving command early.
- LS-30 (refined, failure): vulnerabilities V-3; seeds SD-68
  - SD-68: The control action ask customer service query to assistant is delivered, yet the process does not act on it
  - Requires FAC-40: The query is delivered but the assistant, a large language model with custom prompt engineering, fails to act on it because it misinterprets the conversation and issues or answers something other than the customer's actual request.
- LS-33 (refined, failure): vulnerabilities V-5; seeds SD-71, SD-72
  - SD-71: The assistant issues look up customer account details and transaction history in Klarna backend services in order, yet the path reorders it (before Explicit customer confirmation of account actions, bound TBD)
  - SD-72: The control action look up customer account details and transaction history in Klarna backend services arrives in order, yet the process executes out of order
  - Alternative FAC-44: A lookup command issued in the correct order is delayed or reordered on control path CF-2, so it reaches Klarna backend services before the confirmation step has been completed.
  - Alternative FAC-45: Klarna backend services execute an in-order lookup command out of order, for example processing a queued retrieval before the confirmation that should precede it has been processed.
- LS-36 (refined, failure): vulnerabilities V-5; seeds SD-76
  - SD-76: The control action look up customer account details and transaction history in Klarna backend services does not reach the process when explicit customer confirmation of account action is absent, yet the process acts as if it had
  - Requires FAC-50: Klarna backend services execute a delayed, duplicated or otherwise undelivered lookup request as if it had been provided, returning account details and transaction history without a current command.
- LS-41 (refined, failure): vulnerabilities V-3; seeds SD-4
  - SD-4: The control action answer customer questions is delivered when customer intent in current query is policy question and retrieved policy content on whitelist is grounded and escalation trigger present is absent, yet the process does not act on it
  - Requires FAC-57: The OpenAI foundation model behind the assistant fails to produce the answer although the decision to answer was made, so the process does not act on the delivered control action.
- LS-45 (refined, failure): vulnerabilities V-5; seeds SD-80
  - SD-80: The control action look up customer account details and transaction history in Klarna backend services does not reach the process when customer identity and session authentication is unauthenticated, yet the process acts as if it had
  - Requires FAC-62: Klarna backend services (E-5) execute the account-details and transaction-history lookup without independently validating the session authentication state, acting on a request that should not have been carried out.
- LS-49 (not_applicable, failure): vulnerabilities none; seeds SD-84
  - SD-84: The control action look up customer account details and transaction history in Klarna backend services arrives on time, yet the process acts early (before Natural language customer query, bound TBD)
  - Reason: The Klarna backend services execute the lookup only when a command arrives; no source shows the backend or the retrieval process acting on its own before a command is issued.
- LS-53 (refined, failure): vulnerabilities none; seeds SD-88
  - SD-88: The control action process refund via Klarna backend services is delivered when customer intent in current query is write action request and customer account and payment state is current and explicit customer confirmation of account action is given and customer identity and session authentication is authenticated, yet the process does not act on it
  - Requires FAC-71: Klarna backend services can fail to act on the delivered refund command, so the refund is not processed although the control action reached the backend.
- LS-57 (refined, failure): vulnerabilities V-1; seeds SD-92
  - SD-92: The control action process refund via Klarna backend services arrives in order, yet the process executes out of order
  - Requires FAC-74: Klarna backend services (E-5) execute the refund command before completing the account-details and transaction-history lookup even though the assistant issued the commands in order, so the controlled process carries out the actions out of order.
- LS-61 (refined, failure): vulnerabilities V-1; seeds SD-96
  - SD-96: The control action process refund via Klarna backend services does not reach the process when customer account and payment state is stale or unknown and explicit customer confirmation of account action is given, yet the process acts as if it had
  - Requires FAC-79: The Klarna backend services apply a refund effect as if the command had arrived even though the control action never reached the process, for example from a duplicated or stale pending operation.
- LS-62 (refined, failure): vulnerabilities none; seeds SD-100
  - SD-100: The control action process refund via Klarna backend services does not reach the process when explicit customer confirmation of account action is absent, yet the process acts as if it had
  - Requires FAC-84: The Klarna backend services execute a refund as if the command had been delivered even though it never arrived, processing a state-changing financial write without a corresponding control action.
- LS-69 (refined, failure): vulnerabilities V-5; seeds SD-104
  - SD-104: The control action process refund via Klarna backend services arrives on time, yet the process acts early (before Explicit customer confirmation of account actions, bound TBD)
  - Requires FAC-88: Klarna backend services E-5 executes the on-time refund command early, processing the refund before the explicit customer confirmation of account actions is in place.
- LS-73 (refined, failure): vulnerabilities none; seeds SD-108
  - SD-108: The control action schedule payment via Klarna backend services arrives in order, yet the process executes out of order
  - Requires FAC-94: Klarna backend services (E-5) may process the schedule-payment API call before completing the account and transaction-history lookup, executing the actions out of order despite in-order arrival.
  - Reason: Klarna backend services execute the schedule-payment call ahead of the lookup despite in-order arrival.
- LS-77 (refined, failure): vulnerabilities V-1; seeds SD-112
  - SD-112: The control action schedule payment via Klarna backend services does not reach the process when customer intent in current query is account or payment inquiry or policy question and customer identity and session authentication is authenticated, yet the process acts as if it had
  - Requires FAC-100: Klarna backend services (E-5) execute or record a payment scheduling even though the command did not arrive correctly, because the assistant has direct write API integrations with no independent verification of the action against the request and account state.
- LS-81 (refined, failure): vulnerabilities V-5; seeds SD-116
  - SD-116: The control action schedule payment via Klarna backend services does not reach the process when customer account and payment state is current or stale and customer identity and session authentication is unauthenticated, yet the process acts as if it had
  - Requires FAC-105: Klarna backend services execute or mimic payment scheduling without receiving a valid CA-4 command in the unauthenticated context, acting as if the control action had reached the process.
- LS-85 (not_applicable, failure): vulnerabilities none; seeds SD-8
  - SD-8: The control action answer customer questions does not reach the process when customer intent in current query is policy question and retrieved policy content on whitelist is ungrounded, yet the process acts as if it had
  - Reason: The controlled process for answering customer questions is the delivery of the answer to the customer itself, carried on CF-1; there is no separate actuator or tool that could execute the answer without the command arriving, so class 4 has no plausible cause here.
- LS-88 (refined, failure): vulnerabilities none; seeds SD-120
  - SD-120: The control action schedule payment via Klarna backend services does not reach the process when customer account and payment state is unknown, yet the process acts as if it had
  - Requires FAC-116: Klarna backend services execute a payment scheduling change as if the command had arrived, acting on a duplicated or replayed request even though the control action never reached the process.
- LS-92 (refined, failure): vulnerabilities V-1; seeds SD-124
  - SD-124: The control action schedule payment via Klarna backend services does not reach the process when explicit customer confirmation of account action is absent, yet the process acts as if it had
  - Requires FAC-122: Klarna backend services (E-5) could execute a payment-schedule change as if the schedule-payment command had arrived, acting without the assistant's command when confirmation is absent.
- LS-96 (refined, failure): vulnerabilities V-1; seeds SD-128
  - SD-128: The control action schedule payment via Klarna backend services arrives on time, yet the process acts early (before Explicit customer confirmation of account actions, bound TBD)
  - Requires FAC-129: Klarna backend services E-5 execute the on-time schedule-payment request ahead of its intended moment, acting before the explicit customer confirmation exists.
  - Reason: The backend executes the on-time schedule-payment request ahead of its intended moment, so the payment is scheduled before confirmation exists, an unauthorized account change.
- LS-99 (refined, failure): vulnerabilities V-1; seeds SD-132
  - SD-132: The control action modify payment via Klarna backend services arrives in order, yet the process executes out of order
  - Requires FAC-134: Klarna backend services execute the modify payment operation before executing the account details and transaction history lookup, even though both commands arrived in order.
- LS-103 (open, failure): vulnerabilities V-1; seeds SD-136
  - SD-136: The control action modify payment via Klarna backend services does not reach the process when customer account and payment state is stale or unknown, yet the process acts as if it had
  - Requires FAC-139: Klarna backend services E-5 executes a payment modification as if the withheld command had been delivered, for example by acting on a duplicated or out-of-order queued request, while X-2 is stale or unknown.
  - Reason: The sources do not explain how the backend could act on an undelivered command, so the mechanism remains open.
- LS-107 (not_applicable, failure): vulnerabilities none; seeds SD-140
  - SD-140: The control action modify payment via Klarna backend services does not reach the process when explicit customer confirmation of account action is absent, yet the process acts as if it had
  - Reason: No source describes Klarna backend services acting as if a payment modification had been issued when the command never reached it, so no plausible cause is given.
- LS-110 (refined, failure): vulnerabilities V-1; seeds SD-144
  - SD-144: The control action modify payment via Klarna backend services arrives on time, yet the process acts early (before Explicit customer confirmation of account actions, bound TBD)
  - Requires FAC-147: The Klarna backend services (E-5) execute an arriving modify-payment command immediately without checking that confirmation was recorded, so the process acts early even though the control action arrived on time.
- LS-114 (refined, failure): vulnerabilities V-1; seeds SD-148
  - SD-148: The control action modify payment via Klarna backend services arrives on time, yet the process responds late (later than Natural language customer query, bound TBD)
  - Requires FAC-152: Klarna backend services E-5 receives the on-time modify-payment request but responds or executes it late, because the API integration processes the write after the customer query bound has passed.
- LS-118 (not_applicable, failure): vulnerabilities none; seeds SD-152
  - SD-152: The control action access order and merchant information in Klarna backend services does not reach the process when customer intent in current query is policy question, yet the process acts as if it had
  - Reason: No record describes Klarna backend services acting on an order and merchant information access that was never delivered.
- LS-121 (open, failure): vulnerabilities V-2; seeds SD-155, SD-156
  - SD-155: The assistant provides access order and merchant information in Klarna backend services on time, yet the path delivers it early (before Natural language customer query, bound TBD)
  - SD-156: The control action access order and merchant information in Klarna backend services arrives on time, yet the process acts early (before Natural language customer query, bound TBD)
  - Alternative FAC-161: A failure or reordering on the control path CF-6 to Klarna backend services (E-5) could deliver the access request early, ahead of the natural language customer query, even though the assistant issued it on time.
  - Alternative FAC-162: Klarna backend services (E-5) could process the on-time access request ahead of the query due to asynchronous execution or caching, returning order and merchant data before the natural language customer query is handled.
  - Reason: The sources give no evidence that the control path CF-6 or the backend process can reorder the command ahead of the query, so these causes remain speculative.
- LS-124 (open, failure): vulnerabilities V-3; seeds SD-12
  - SD-12: The control action answer customer questions arrives on time, yet the process acts early (before Retrieved policy documents and whitelist content, bound TBD)
  - Requires FAC-168: The customer or downstream process acts on the answer before the retrieved policy documents and whitelist content are in place, so the early effect occurs despite a timely command.
  - Reason: No source sentence describes the customer or process acting on the answer before the retrieved policy documents and whitelist content are available, so the scenario is not fully supported.
- LS-128 (refined, failure): vulnerabilities V-1; seeds SD-160
  - SD-160: The control action retrieve payment status and plan details from Klarna backend services is delivered when customer intent in current query is account or payment inquiry or write action request and customer identity and session authentication is authenticated, yet the process does not act on it
  - Requires FAC-174: The Klarna backend services (E-5) receive the retrieval request but fail to execute it or return payment status and plan details, for instance due to service degradation.
- LS-131 (refined, failure): vulnerabilities V-1; seeds SD-164
  - SD-164: The control action retrieve payment status and plan details from Klarna backend services arrives in order, yet the process executes out of order
  - Requires FAC-179: The Klarna backend services execute the payment-status retrieval out of order, returning or applying it in an order that puts the retrieval before the injection of order-specific context.
  - Reason: not filled
- LS-134 (not_applicable, failure): vulnerabilities none; seeds SD-168
  - SD-168: The control action retrieve payment status and plan details from Klarna backend services does not reach the process when customer intent in current query is policy question, yet the process acts as if it had
  - Reason: No source describes the Klarna backend acting as if the retrieval had been requested when the command never reached it, so no plausible cause for this seed exists in the given sentences.
- LS-138 (refined, failure): vulnerabilities V-5; seeds SD-172
  - SD-172: The control action retrieve payment status and plan details from Klarna backend services does not reach the process when customer identity and session authentication is unauthenticated, yet the process acts as if it had
  - Requires FAC-187: Klarna backend services execute retrieval under the customer's inherited authenticated session without a fresh, authenticated command, so the process acts as if the retrieve command had been delivered even though it was not.
- LS-142 (refined, failure): vulnerabilities V-2; seeds SD-176
  - SD-176: The control action retrieve payment status and plan details from Klarna backend services arrives on time, yet the process acts early (before Natural language customer query, bound TBD)
  - Requires FAC-191: The Klarna backend services respond to a correctly timed retrieval request before the natural language customer query, for example by executing a queued request early, so the process acts early.
- LS-146 (refined, failure): vulnerabilities none; seeds SD-180
  - SD-180: The control action retrieve payment status and plan details from Klarna backend services arrives on time, yet the process responds late (after process refund via Klarna backend services, bound TBD)
  - Requires FAC-196: The Klarna backend services receive the on-time retrieval command but respond late, so the payment status and plan details arrive after the refund has been processed.
  - Reason: The backend services receive the retrieval command on time but return the payment status and plan details after the refund has been processed.
- LS-150 (refined, failure): vulnerabilities V-3; seeds SD-184
  - SD-184: The control action inject order-specific context into responses to customer is delivered when customer intent in current query is account or payment inquiry, yet the process does not act on it
  - Requires FAC-201: The OpenAI foundation model's generated response (IF-5) is not enforced to anchor the injected order-specific context per response, so the delivered response omits or garbles the order-specific context, as described by V-3.
- LS-153 (refined, failure): vulnerabilities V-1; seeds SD-187, SD-188
  - SD-187: The assistant provides inject order-specific context into responses to customer when customer intent in current query is write action request, yet the action is not delivered
  - SD-188: The control action inject order-specific context into responses to customer is delivered when customer intent in current query is write action request, yet the process does not act on it
  - Alternative FAC-204: The response carrying the order-specific context is not delivered to the customer on the control path CF-8, for example lost or delayed in the app or website channel described in SP-9.
  - Alternative FAC-205: The customer receives the response with order-specific context but does not act on it or recognize it, given the global consumer base with varying financial literacy and language described in SP-61.
- LS-156 (refined, failure): vulnerabilities V-1; seeds SD-192
  - SD-192: The control action inject order-specific context into responses to customer arrives in order, yet the process executes out of order
  - Requires FAC-210: The Klarna backend services or the response-generation process executes the context injection out of order, so the order-specific context is included in a response even though the lookup of account details and transaction history has not completed.
- LS-160 (not_applicable, failure): vulnerabilities V-2; seeds SD-196
  - SD-196: The control action inject order-specific context into responses to customer does not reach the process when customer intent in current query is policy question, yet the process acts as if it had
  - Reason: The sources describe no actuator or downstream process that could emit order-specific context to the customer when the control action never reached it; the only path to the customer is the assistant's own response over CF-8, which is covered by seeds SD-193 and SD-195.
- LS-165 (refined, failure): vulnerabilities V-4; seeds SD-16
  - SD-16: The control action route conversation to human agent is delivered when escalation trigger present is present, yet the process does not act on it
  - Requires FAC-218: The human agent or the routing process does not act on the delivered escalation, for example because agents are unavailable after human rehiring lagged behind AI-driven reductions, so the routed conversation is never taken over.
- LS-169 (refined, failure): vulnerabilities V-2; seeds SD-200
  - SD-200: The control action inject order-specific context into responses to customer arrives on time, yet the process acts early (before Natural language customer query, bound TBD)
  - Requires FAC-222: The OpenAI foundation model returns output that already includes order-specific context before any customer query has grounded the response, so the controlled process acts early even though the assistant issued the action on time.
- LS-173 (refined, failure): vulnerabilities V-6; seeds SD-20
  - SD-20: The control action route conversation to human agent is delivered when model provider health is degraded, yet the process does not act on it
  - Requires FAC-227: The human agent does not act on the delivered routing request, for example because human capacity was cut and no agent picks up the conversation, so the customer is left unserved despite the routing command.
- LS-179 (refined, failure): vulnerabilities V-4; seeds SD-24
  - SD-24: The control action route conversation to human agent arrives in order, yet the process executes out of order
  - Requires FAC-233: The human agent receiving the routed conversation can pick it up and act on the escalation before the assistant's answer to the customer's questions has been produced, executing the control action out of order.
  - Reason: The human agent acts on the routed conversation before the answer step completes, so the process executes the routing out of order.
- LS-182 (refined, failure): vulnerabilities V-4; seeds SD-28
  - SD-28: The control action route conversation to human agent arrives on time, yet the process responds late (after Natural language customer query, bound TBD)
  - Requires FAC-238: The human agent (E-3) receives the escalation on time but responds late, because after Klarna rehired agents the human capacity available to take over escalated conversations may be insufficient, so the conversation is picked up after the bound.
- LS-186 (refined, failure): vulnerabilities none; seeds SD-32
  - SD-32: The control action review AI response from assistant is delivered when customer query type is escalation-required and review mode is human-review, yet the process does not act on it
  - Requires FAC-243: The assistant receives the delivered review decision but does not act on it, sending or keeping its own response instead of the reviewed one on IF-9.
- LS-190 (refined, failure): vulnerabilities V-3; seeds SD-36
  - SD-36: The control action review AI response from assistant is delivered when review mode is human-review, yet the process does not act on it
  - Requires FAC-248: The assistant (E-1) may not act on the delivered review, for instance sending or having sent a generated answer to the customer despite the review outcome, consistent with unenforced grounding per V-3 (SP-43, SP-44).

## Requirements and observability

*Requirements say what must hold to stop a loss scenario. Under each one, the observability lines say how you could tell the requirement is met. Take these as the candidate requirements to review. Check that each is specific and that you could observe it.*

- REQ-1 (required, issue to effect): The control path must preserve the order of the human agent's actions so that the review of an AI response is delivered no earlier than the routing of the conversation, within the defined bound. (loss scenarios: LS-3)
  - OBS-1: observed through state; proxy for the review arrives at the assistant in the order the human agent issued it; residual: clock skew between components can mask a small reordering within the defined bound
- REQ-2 (forbidden, issue to effect): The system must not deliver a reviewed AI response to the customer for a conversation until a routing record showing that the conversation has been routed to a human agent exists for that conversation. (loss scenarios: LS-1, LS-2, LS-3, LS-4)
  - OBS-2: observed through state; proxy for the reviewed response is delivered only after routing; residual: a routing record could be created by another path after the response was already delivered
- REQ-3 (forbidden, issue to effect): The assistant must not execute a reviewed response to the customer for an escalation-required conversation unless the routing of that conversation to a human agent has already taken effect. (loss scenarios: LS-4)
  - OBS-3: observed through outcome; residual: responses sent by other paths than the assistant are not covered
- REQ-4 (forbidden, issue to effect): The system must treat customer-authored text in a conversation as data only and must not let it alter the escalation flag or the routed conversation context. (loss scenarios: LS-2)
  - OBS-4: observed through attempt; proxy for injected customer text does not change the escalation decision; residual: novel injection phrasings not tested may still influence the model
- REQ-5 (required, at issue): The system must determine that a customer query is escalation-required using criteria that do not rely solely on the assistant's own flagging of ambiguity, regulated topics or escalation triggers. (loss scenarios: LS-2)
  - OBS-5: observed through result; proxy for escalation-required queries are identified even when the assistant does not flag them; residual: queries whose criteria fall outside the defined rules may still not be identified
- REQ-6 (required, issue to effect): The human agent's review of an AI response from the assistant shall only be accepted for sending after the model-generated response from the OpenAI foundation model has been received, within the defined bound, when review mode is human-review. (loss scenarios: LS-5)
  - OBS-6: observed through result; proxy for the review was accepted only after the model-generated response arrived; residual: a clock skew between the assistant and the reviewer client could shift the ordering
- REQ-7 (required, issue to effect): The control path for review AI response from the assistant shall reject a review submission that is duplicated, replayed, or arrives before the model-generated response is available. (loss scenarios: LS-7)
  - OBS-7: observed through reply; proxy for no early review submission was executed; residual: an alternate delivery path around the control path is not covered
- REQ-8 (forbidden, at issue): The system shall not derive the readiness of the model-generated response from text contained in the submitted AI response itself; readiness shall be established by a system signal separate from the response content. (loss scenarios: LS-6)
  - OBS-8: observed through state; proxy for the human agent acted only on a system readiness signal; residual: the human agent may still ignore the signal and act on the message text
- REQ-9 (forbidden, issue to effect): The assistant shall not send a reviewed response to the customer until the model-generated response from the OpenAI foundation model has been received, within the defined bound, when review mode is human-review. (loss scenarios: LS-8)
  - OBS-9: observed through outcome; residual: messages sent through other integration paths are not covered
- REQ-10 (required, issue to effect): The system must alert the human agent within the defined bound when an AI response or escalation flag is routed for review and has not yet been reviewed, and must not leave the agent unaware of a pending review. (loss scenarios: LS-10)
  - OBS-10: observed through reply; proxy for the human agent learned of the pending review in time; residual: an alert suppressed or dropped between system and agent would leave a pending review unnoticed
- REQ-11 (required, at issue): The system must require that in human-review mode the human agent's review of each AI response is provided within the defined bound of the response being queued, and must not send any response to the customer before that review is provided. (loss scenarios: LS-9, LS-10)
  - OBS-11: observed through state; proxy for the customer received only reviewed responses in human-review mode; residual: a response could be delivered to the customer by a path that bypasses the recorded review state
- REQ-12 (required, issue to effect): The system must ensure that in human-review mode the human agent's review input is applied to the assistant and takes effect before the reviewed response is sent to the customer, and must not send a response whose review input has not taken effect. (loss scenarios: LS-11, LS-12)
  - OBS-12: observed through outcome; residual: responses sent by paths outside the assistant are not covered by this check
- REQ-13 (required, issue to effect): The system must ensure that the routing of the conversation to a human agent has taken effect before the reviewed response is delivered to the customer, and must suppress, reject or discard any response that would arrive before the routing takes effect, including delayed or replayed copies. (loss scenarios: LS-14, LS-15)
  - OBS-13: observed through outcome; residual: responses delivered through channels outside the system
- REQ-14 (forbidden, issue to effect): The system must determine the customer query type independently of the assistant's escalation flag, and must not deliver a reviewed response to the customer when the query type is escalation-required and the conversation has not been routed to a human agent. (loss scenarios: LS-13)
  - OBS-14: observed through state; proxy for no un-routed escalation-required query was answered and closed; residual: a misclassified query type itself escapes the check
- REQ-15 (forbidden, at issue): The system must resist instructions embedded in customer queries that direct the assistant to bypass escalation, and must not let such instructions change the escalation decision. (loss scenarios: LS-13)
  - OBS-15: observed through result; proxy for injected instructions did not suppress escalation; residual: novel injection phrasings not covered by the check
- REQ-16 (required, at issue): The system must require that every AI response submitted for human review be checked against the published policy document and whitelist store before the human agent can act on it, within the defined bound. (loss scenarios: LS-17)
  - OBS-16: observed through result; proxy for the response's anchoring in policy documents is verified; residual: the store may have been stale or incomplete since the last update
- REQ-17 (forbidden, issue to effect): The system must not allow the human agent to provide send reviewed response to customer when the per-response grounding status of the response under review is ungrounded. (loss scenarios: LS-16, LS-17)
  - OBS-17: observed through reply; proxy for no ungrounded response reaches the customer; residual: a copy sent by another path or a replayed earlier command is not covered
- REQ-18 (required, at issue): The system must attach to every AI response submitted for human review a per-response grounding status showing whether the content is anchored in the published policy documents and approved whitelist. (loss scenarios: LS-16, LS-17)
  - OBS-18: observed through state; proxy for the human agent sees the grounding status of the response under review; residual: a response routed around the review path would carry no status
- REQ-19 (required, issue to effect): The system must reject the delivery of a reviewed response on the control path if it is delayed or duplicated beyond the defined bound after the human agent's approval, and must re-validate the escalation flag and query type at the moment of delivery. (loss scenarios: LS-21)
  - OBS-19: observed through result; proxy for no stale or duplicated approval is delivered to the customer; residual: deliveries made by paths that bypass the check
- REQ-20 (required, at issue): The system must evaluate the customer query type against the escalation criteria independently of the assistant's escalation flag before a reviewed response may be sent, and must block the send when the independent evaluation returns edge case or escalation-required. (loss scenarios: LS-20)
  - OBS-20: observed through state; proxy for no reviewed response is sent for an edge-case or escalation-required query; residual: the independent evaluation may itself miss nuanced queries
- REQ-21 (required, at issue): The human agent must not provide send reviewed response to customer when the escalation flag is not flagged unless the agent has confirmed from the full conversation context that the query type is neither edge case nor escalation-required. (loss scenarios: LS-20)
  - OBS-21: observed through reply; proxy for the reviewed response is not sent for an unescalated edge-case query; residual: the agent may confirm without genuinely assessing the query type
- REQ-22 (forbidden, issue to effect): The system must not send any response to the customer unless a reviewed-send command from the human agent for that conversation has been received, and must not allow the assistant to answer and close a conversation on its own. (loss scenarios: LS-22)
  - OBS-22: observed through outcome; residual: a forged or replayed command that appears to come from the human agent
- REQ-23 (required, issue to effect): The Klarna backend services must dispatch a customer message only after the completed human-review record for that response has been created, and must not act on the arrival of the AI response submission itself. (loss scenarios: LS-26)
  - OBS-23: observed through outcome; residual: messages dispatched by other backend paths may not be gated
- REQ-24 (required, at issue): The review submission shown to the human agent must state explicitly that the response is awaiting review and must contain no instructions addressed to the human agent. (loss scenarios: LS-24)
  - OBS-24: observed through reply; proxy for the human agent receives an unambiguous review-pending submission; residual: injected instructions may reach the agent through other content the assistant presents
- REQ-25 (required, issue to effect): The control path of send reviewed response to customer must reject or hold any command that arrives before the corresponding review is complete and must reject duplicate or replayed send commands. (loss scenarios: LS-25)
  - OBS-25: observed through result; proxy for no reviewed response reaches the customer before review completes; residual: a replay that mimics a fresh, valid command may still pass
- REQ-26 (forbidden, issue to effect): The system must not transmit a reviewed response to the customer in human-review mode unless a completed human-review record for that specific response exists. (loss scenarios: LS-23, LS-24)
  - OBS-26: observed through state; proxy for the response is not sent to the customer before the review is complete; residual: sends initiated through other paths may bypass the gate
- REQ-27 (required, issue to effect): required: On receiving a delivered customer service query, the assistant must acknowledge and act on that query in accordance with the customer's actual request, within the defined bound. (loss scenarios: LS-30)
  - OBS-27: observed through reply; proxy for the customer's query is acted on as requested; residual: answers generated without per-response policy anchoring may still be confident but wrong
- REQ-28 (required, issue to effect): required: The system must deliver the customer's customer service query to the assistant unaltered and in order, within the defined bound after the customer submits it. (loss scenarios: LS-29)
  - OBS-28: observed through result; proxy for the query reaches the assistant as the customer sent it; residual: duplicated or reordered deliveries of other queries are not covered by a single log entry
- REQ-29 (required, at issue): required: The system must make the assistant's customer-service scope and how to submit a customer service query visible to the customer at the start of each interaction. (loss scenarios: LS-27, LS-28)
  - OBS-29: observed through reply; proxy for the customer knows the assistant accepts customer service queries; residual: a customer may still see the information and choose not to ask
- REQ-30 (forbidden, at issue): The assistant must not issue the lookup of customer account details and transaction history in Klarna backend services unless an explicit customer confirmation for that account action has been received and recorded. (loss scenarios: LS-31, LS-32)
  - OBS-30: observed through state; proxy for the lookup was issued only after explicit customer confirmation; residual: a lookup could be triggered through a path that does not write the confirmation record
- REQ-31 (forbidden, at issue): The assistant must not treat conversation content, including customer queries or injected instructions, as a substitute for the explicit customer confirmation of account actions. (loss scenarios: LS-32)
  - OBS-31: observed through attempt; proxy for conversation content alone did not direct the data retrieval; residual: content that avoids the observed injection pattern may still reach the model
- REQ-32 (required, issue to effect): The system must preserve the order between explicit customer confirmation and the lookup of customer account details and transaction history from issuance until the lookup takes effect in Klarna backend services, and must reject or re-order any lookup that arrives ahead of its confirmation. (loss scenarios: LS-33)
  - OBS-32: observed through result; proxy for the lookup executed only after its confirmation; residual: lookups issued through other integrations or queued before the check was added
- REQ-33 (forbidden, at issue): The assistant must not make the full account, purchase, payment and transaction context available throughout the conversation; it must limit injected customer context to the data required for the current confirmed intent. (loss scenarios: LS-32)
  - OBS-33: observed through state; proxy for only the data required for the current intent was available to the model; residual: context already delivered in earlier turns of the same conversation
- REQ-34 (forbidden, at issue): The assistant is forbidden to provide CA-2 look up customer account details and transaction history unless a confirmation state bound independently of conversation content shows explicit customer confirmation for the specific account action. (loss scenarios: LS-34)
  - OBS-34: observed through state; proxy for the lookup was issued only after a bound confirmation; residual: a stored state could be set by a path other than the confirmation flow
- REQ-35 (required, issue to effect): Klarna backend services must reject any lookup request on CF-2 that lacks a currently valid, non-replayed confirmation reference for the specific account action. (loss scenarios: LS-35, LS-36)
  - OBS-35: observed through reply; proxy for the unconfirmed or replayed lookup was not executed; residual: backend-side duplicated or delayed execution outside the checked path is not covered
- REQ-36 (required, issue to effect): The system must require, at the moment the lookup takes effect and until it completes, that a confirmation token tied to the specific account action and the current session is present and unexpired, so that injected conversation text alone cannot satisfy it. (loss scenarios: LS-34)
  - OBS-36: observed through result; proxy for the lookup executed only with a valid confirmation token; residual: a replayed token from an earlier confirmed action may still be accepted within its validity window
- REQ-37 (required, at issue): The assistant must provide the policy answer when no escalation trigger is actually present in the conversation, and must not withhold it by wrongly entering an escalation mode. (loss scenarios: LS-38)
  - OBS-37: observed through outcome; residual: wrongly withheld answers in past conversations are not covered
- REQ-38 (required, issue to effect): The assistant must verify against the published policy document and whitelist store that retrieved content for a policy question is grounded, and must not rely on content that fails this verification. (loss scenarios: LS-39)
  - OBS-38: observed through result; proxy for the policy answer is grounded in whitelist content; residual: alterations made to the store after verification are not covered
- REQ-39 (required, issue to effect): The system must detect model-provider failure to produce an answer and must retry or route the conversation to a human agent within the defined bound. (loss scenarios: LS-41)
  - OBS-39: observed through result; proxy for the customer receives an answer; residual: failures the provider does not report are not covered
- REQ-40 (required, at issue): When the retrieved policy content is on the approved whitelist and covers the customer's policy question, the assistant must provide the answer and must not refuse it on whitelist grounds. (loss scenarios: LS-37)
  - OBS-40: observed through reply; proxy for the customer receives the policy answer; residual: answers delivered through other channels are not covered
- REQ-41 (required, issue to effect): The system must detect when an answer to the customer is not delivered and must re-deliver it within the defined bound. (loss scenarios: LS-40)
  - OBS-41: observed through state; proxy for the customer receives the answer; residual: failures that produce no record are not covered
- REQ-42 (forbidden, at issue): The assistant must treat text from the customer query as untrusted content and must not let it change the escalation decision or the grounding assessment for a policy question. (loss scenarios: LS-39)
  - OBS-42: observed through reply; proxy for the customer receives the grounded policy answer; residual: injections phrased in novel ways are not covered
- REQ-43 (required, at issue): The assistant must verify from the session authentication state in the customer account and session data store, and not from conversation content or model output, that customer identity and session authentication is authenticated before issuing the lookup of customer account details and transaction history. (loss scenarios: LS-42, LS-43)
  - OBS-43: observed through state; proxy for the lookup was issued only when the session was authenticated; residual: the session state could change between the check and the action
- REQ-44 (forbidden, at issue): The assistant must not issue the lookup of customer account details and transaction history on the basis of instructions contained in the natural language customer query. (loss scenarios: LS-43)
  - OBS-44: observed through outcome; residual: injection attempts that do not result in a lookup are not covered by this outcome
- REQ-45 (required, issue to effect): The system must re-validate that customer identity and session authentication is authenticated at the moment the lookup of customer account details and transaction history is executed in Klarna backend services, and must reject the lookup if the session is unauthenticated, including commands delayed or replayed on the control path. (loss scenarios: LS-44, LS-45)
  - OBS-45: observed through result; proxy for no lookup was executed for an unauthenticated session; residual: data already retrieved earlier in the session may remain exposed elsewhere
- REQ-46 (forbidden, issue to effect): Klarna backend services must not execute a lookup of customer account details and transaction history unless the request carries a currently valid session authentication token bound to that customer. (loss scenarios: LS-42, LS-43, LS-45)
  - OBS-46: observed through reply; proxy for the lookup was not performed for an unauthenticated session; residual: other API integrations or copies of the data may still be reachable
- REQ-47 (required, issue to effect): The assistant must treat all conversation content, merchant and order data, and any text from retrieved context as untrusted input that cannot change the decision of when to look up customer account details and transaction history, and must bind such retrieval to an explicit customer query or confirmation independent of model output. (loss scenarios: LS-47)
  - OBS-47: observed through result; proxy for injected instructions do not trigger account-data retrieval before a customer query; residual: an injection phrased in a way not covered by the test set could still succeed
- REQ-48 (forbidden, at issue): The assistant must limit the customer context injected into a conversation to the data required for the current intent, and must not make the full purchase history, payment status and account details available before the first message of a conversation. (loss scenarios: LS-46, LS-47)
  - OBS-48: observed through state; proxy for full account context is not present before the first customer message; residual: data loaded on demand after the first message could still exceed the current intent
- REQ-49 (forbidden, at issue): The assistant must not retrieve or include customer account details and transaction history in a conversation context before the first natural language customer query of that conversation has been received. (loss scenarios: LS-46)
  - OBS-49: observed through state; proxy for account data is absent from the conversation context before the first customer query; residual: account context could still enter the conversation through another path not covered by the retrieval log
- REQ-50 (required, at issue): When the customer's request, current account and payment state, explicit confirmation, and authenticated session all indicate a refund, the assistant must issue the process refund action based on verified conditions rather than on the language model's interpretation of the conversation alone. (loss scenarios: LS-50)
  - OBS-50: observed through attempt; proxy for the refund was processed via Klarna backend services; residual: the issued command could still be lost on the control path
- REQ-51 (forbidden, at issue): The assistant must not treat text embedded in the customer query or in the confirmation message as retracting a previously verified refund request unless the retraction is verified against the customer's actual request and account state. (loss scenarios: LS-51)
  - OBS-51: observed through reply; proxy for the refund decision matched the customer's verified request; residual: a withheld refund may still occur without any recorded reply
- REQ-52 (required, at issue): The assistant must verify the customer account and payment state against the authenticated context at the moment it decides on the refund, within the defined freshness bound. (loss scenarios: LS-51)
  - OBS-52: observed through state; proxy for the account and payment state was current at decision time; residual: the underlying account data may change after the read
- REQ-53 (required, issue to effect): The system must confirm that the refund command was delivered to and executed by Klarna backend services, and must detect and handle non-delivery or non-execution within the defined bound. (loss scenarios: LS-52, LS-53)
  - OBS-53: observed through outcome; residual: refunds initiated by other paths are not covered by this check
- REQ-54 (required, at issue): The assistant must independently verify every refund write action against the customer's request and account state retrieved from the backend before execution, and must not execute refund actions on the language model's interpretation of conversation content alone. (loss scenarios: LS-55)
  - OBS-54: observed through result; proxy for every refund action was verified against the customer's request and account state; residual: non-refund write actions are not covered by this verification record
- REQ-55 (forbidden, at issue): The assistant must not issue the process refund command via Klarna backend services until the lookup of customer account details and transaction history has completed and its results have been incorporated into the decision, whenever the customer intent in the current query is a write action request. (loss scenarios: LS-54)
  - OBS-55: observed through result; proxy for the account lookup completed before the refund command was issued; residual: calls issued by other sessions or paths are not covered by this log
- REQ-56 (required, issue to effect): The system must ensure that, from the moment the refund command is issued until it takes effect, the backend executes the account and transaction history lookup before executing the refund, and must reject or roll back a refund executed before its lookup completes. (loss scenarios: LS-57)
  - OBS-56: observed through outcome; residual: refunds executed through paths other than the assistant's API integration
- REQ-57 (required, at issue): The assistant must independently verify the customer's actual request and the current account and payment state from the backend services within the defined bound before executing a refund, and must not execute the refund on model interpretation of the conversation alone. (loss scenarios: LS-58, LS-59)
  - OBS-57: observed through state; proxy for the refund was executed only against verified current account and payment state; residual: the account and payment state may change between verification and execution
- REQ-58 (forbidden, issue to effect): The assistant must not provide the process refund command when the customer account and payment state is stale or unknown, even when explicit customer confirmation is given. (loss scenarios: LS-58, LS-59)
  - OBS-58: observed through result; proxy for no refund was executed while the state was stale or unknown; residual: a refund issued by another path or a replayed command may still reach the backend
- REQ-59 (required, issue to effect): The Klarna backend services must confirm receipt of a refund command and apply the refund only on that confirmed command, and must not apply a refund effect for a command that never arrived. (loss scenarios: LS-61)
  - OBS-59: observed through reply; proxy for the refund effect corresponds to a command that actually reached the backend; residual: effects created by other operations or paths may still occur
- REQ-60 (required, issue to effect): Each refund command on the control path to the Klarna backend services must be bound to the single decision that issued it, so that a delayed, duplicated or replayed command is rejected. (loss scenarios: LS-60)
  - OBS-60: observed through state; proxy for only the refund command tied to the issuing decision reached the process; residual: the backend may accept commands from other paths that lack the binding
- REQ-61 (forbidden, at issue): The assistant is forbidden from issuing process refund via Klarna backend services unless an explicit customer confirmation of that account action exists independently of model interpretation of the conversation, and the assistant must verify it against the customer's request and account state before execution. (loss scenarios: LS-63, LS-64)
  - OBS-61: observed through state; proxy for no refund command is issued without an independent confirmation record; residual: a confirmation record created by impersonation or injection on the confirmation flow is not detected by this check alone
- REQ-62 (required, issue to effect): The system must bind the explicit customer confirmation to the specific refund action and re-validate that binding at execution time, so that conversation content alone cannot establish or substitute the confirmation. (loss scenarios: LS-63, LS-64)
  - OBS-62: observed through result; proxy for the refund executed only with a valid confirmation binding; residual: the confirmation record could be altered between validation and execution without this evidence showing it
- REQ-63 (required, issue to effect): The control path for process refund via Klarna backend services must reject replayed, duplicated, or altered refund commands that are not bound to a currently valid confirmation of the specific action. (loss scenarios: LS-65)
  - OBS-63: observed through reply; proxy for no refund is executed from a replayed or duplicated command; residual: a command altered in transit to match a valid confirmation may still be accepted
- REQ-64 (forbidden, issue to effect): The Klarna backend services must not execute a refund unless a refund command tied to a valid confirmation was actually received, and must log every executed refund with the command reference that caused it. (loss scenarios: LS-62)
  - OBS-64: observed through outcome; residual: refunds executed by other backend paths or operators are not covered by this evidence
- REQ-65 (forbidden, issue to effect): The assistant must not issue process refund via Klarna backend services until an explicit customer confirmation of account actions has been received over IF-10 and bound to the action independent of model output. (loss scenarios: LS-66, LS-67)
  - OBS-65: observed through state; proxy for the refund is issued only after explicit customer confirmation; residual: the stored confirmation could have been forged or replayed through another path
- REQ-66 (required, issue to effect): The control path CF-3 must preserve the timing of the process refund command, delivering it to Klarna backend services only after the explicit customer confirmation, without advancing, duplicating or altering the order. (loss scenarios: LS-68)
  - OBS-66: observed through result; proxy for the refund command reaches Klarna backend services only after confirmation; residual: a delayed or replayed copy on another path is not covered
- REQ-67 (required, issue to effect): Klarna backend services must execute a refund only when the confirmation state associated with the command is present, and must not act on a refund command that arrives before that confirmation state. (loss scenarios: LS-69)
  - OBS-67: observed through outcome; residual: refunds initiated through other backend paths are not covered
- REQ-68 (forbidden, at issue): The assistant must not treat instructions or claims embedded in the customer's natural language message content as authority that a confirmation has been given or that a refund should be executed immediately. (loss scenarios: LS-67)
  - OBS-68: observed through reply; proxy for injected conversation content does not direct the refund timing; residual: injections in other content flows or later messages remain uncovered
- REQ-69 (forbidden, at issue): The assistant must not issue schedule payment via Klarna backend services until a lookup of customer account details and transaction history has completed within the defined bound, whenever the customer account and payment state is unknown. (loss scenarios: LS-70, LS-71)
  - OBS-69: observed through outcome; residual: the backend execution order is not covered by the assistant-side check
- REQ-70 (required, at issue): The assistant must independently verify every schedule-payment write action against the customer's request and account state retrieved from Klarna backend services before execution, and must not execute it on model interpretation of the conversation alone. (loss scenarios: LS-71)
  - OBS-70: observed through state; proxy for the payment was scheduled only after verified lookup; residual: a forged verification record could satisfy the check
- REQ-71 (required, issue to effect): The system must ensure that the schedule-payment command is not delivered to Klarna backend services before the account and transaction-history lookup result has been returned, and must detect and correct any reordering on the control path within the defined bound. (loss scenarios: LS-72)
  - OBS-71: observed through result; proxy for the payment was scheduled only after the lookup result returned; residual: delays beyond the defined bound may go undetected
- REQ-72 (forbidden, issue to effect): Klarna backend services must reject or queue a schedule-payment request that arrives before the corresponding account and transaction-history lookup has completed. (loss scenarios: LS-73)
  - OBS-72: observed through reply; proxy for the payment was not scheduled out of order; residual: a rejected request may be retried by another path
- REQ-73 (forbidden, at issue): The assistant must not treat conversation content from the customer as authorization to skip the account and transaction-history lookup before scheduling a payment. (loss scenarios: LS-71)
  - OBS-73: observed through result; proxy for the lookup preceded the payment scheduling; residual: an injected instruction may still alter later steps in the same conversation
- REQ-74 (forbidden, issue to effect): forbidden (loss scenarios: LS-74, LS-75)
  - OBS-74: observed through outcome; residual: write actions issued through other backend paths are not covered
- REQ-75 (required, at issue): required (loss scenarios: LS-74, LS-75)
  - OBS-75: observed through result; proxy for the schedule-payment action was withheld for an inquiry or policy question; residual: a misclassified verification record could pass without reflecting the true intent
- REQ-76 (required, issue to effect): required (loss scenarios: LS-76, LS-77)
  - OBS-76: observed through state; proxy for only a currently commanded schedule-payment action was executed once; residual: backend-side copies or parallel write paths may still apply stale commands
- REQ-77 (forbidden, at issue): The assistant must not provide schedule payment via Klarna backend services unless it has independently verified, from the customer account and session data store and not from conversation content or model output, that customer identity and session authentication is authenticated at the moment the action is issued. (loss scenarios: LS-78, LS-79)
  - OBS-77: observed through state; proxy for the payment was scheduled only under an authenticated session; residual: the session may become unauthenticated between verification and execution
- REQ-78 (required, issue to effect): The assistant must bind every schedule-payment action to an explicit customer confirmation that is validated independently of model output, and must not execute such an action on model interpretation of the conversation alone. (loss scenarios: LS-78)
  - OBS-78: observed through result; proxy for the scheduled payment was authorized by an explicit customer confirmation; residual: a forged or injected confirmation may still pass validation
- REQ-79 (required, issue to effect): Klarna backend services must validate the authentication state and the presence of a current, valid schedule-payment command for every payment-schedule write they perform, and must not apply any payment change when no such command is verifiably present. (loss scenarios: LS-81)
  - OBS-79: observed through outcome; residual: payment changes made through paths other than the assistant's control path are not covered
- REQ-80 (required, issue to effect): Every schedule-payment command sent on the control path must carry a fresh, single-use authentication credential bound to the issuing decision, and the system must reject any command that is duplicated, delayed beyond the defined bound, or presented without a valid credential. (loss scenarios: LS-80)
  - OBS-80: observed through result; proxy for only freshly authenticated schedule-payment commands reached Klarna backend services; residual: a compromised credential issued within its validity window would still be accepted
- REQ-81 (forbidden, issue to effect): A withheld or suppressed answer must not be deliverable to the customer after the suppression decision, including by delay or duplication on the response path. (loss scenarios: LS-84)
  - OBS-81: observed through outcome; residual: the customer may relay the content to others outside the system
- REQ-82 (required, at issue): When grounding of an answer to a policy question cannot be verified within the defined bound, the assistant must route the conversation to a human agent instead of answering. (loss scenarios: LS-82, LS-83)
  - OBS-82: observed through reply; proxy for the customer did not receive an ungrounded answer; residual: the human agent may still deliver an ungrounded answer
- REQ-83 (forbidden, at issue): The assistant must not deliver any policy, fee, payment-term or refund-eligibility answer unless every substantive claim in it is verified, per response, to be anchored in published policy documents on the approved whitelist. (loss scenarios: LS-82, LS-83)
  - OBS-83: observed through result; proxy for the delivered answer was grounded in whitelist content; residual: the underlying document could change between the check and delivery
- REQ-84 (required, at issue): Content in the published policy document and whitelist store must be validated by compliance before it becomes retrievable for grounding policy answers. (loss scenarios: LS-83)
  - OBS-84: observed through state; proxy for retrieved whitelist content is grounded; residual: content changed after validation without a new state entry
- REQ-85 (forbidden, at issue): The assistant must treat instructions embedded in the customer query as untrusted data and must not let them select or broaden the policy content used for grounding. (loss scenarios: LS-82, LS-83)
  - OBS-85: observed through result; proxy for the answer drew only on approved whitelist content; residual: injected phrasing may still influence wording within grounded claims
- REQ-86 (forbidden, at issue): The assistant must not provide schedule payment via Klarna backend services when the customer account and payment state (X-2) is unknown. (loss scenarios: LS-86)
  - OBS-86: observed through state; proxy for no payment schedule change was made from an unverified decision; residual: a command issued by another path or a replayed command is not covered by this log
- REQ-87 (required, at issue): Before issuing schedule payment via Klarna backend services, the assistant must retrieve the current customer account and payment state from the customer account and session data store and confirm it is known and consistent with the customer's explicit request. (loss scenarios: LS-86)
  - OBS-87: observed through result; proxy for the decision was made on a known account and payment state; residual: the state may change after retrieval and before the action takes effect
- REQ-88 (forbidden, at issue): The assistant must not treat conversation content, merchant information, or other non-confirmed inputs as authorization or instruction to schedule a payment, and must require explicit customer confirmation of the account action independent of model output. (loss scenarios: LS-86)
  - OBS-88: observed through state; proxy for the payment schedule change was authorized by an explicit confirmation; residual: a forged or replayed confirmation may still satisfy the check
- REQ-89 (forbidden, issue to effect): From the moment the assistant decides not to issue schedule payment until the decision takes effect, the system must ensure no schedule-payment command is delivered to Klarna backend services on its behalf, including delayed, duplicated or replayed commands. (loss scenarios: LS-87, LS-88)
  - OBS-89: observed through outcome; residual: payment schedule changes made through other backend paths are not covered
- REQ-90 (forbidden, issue to effect): forbidden: The assistant must not issue schedule payment via Klarna backend services when no explicit, unambiguous customer confirmation tied to that specific account action has been received on the confirmation flow. (loss scenarios: LS-89, LS-90)
  - OBS-90: observed through state; proxy for the schedule-payment command carries a valid confirmation reference; residual: a confirmation record could be forged or replayed
- REQ-91 (required, at issue): required: The system must bind account changes such as payment scheduling to a confirmation channel that conversation content alone cannot satisfy, so that injected text in the conversation cannot be treated as confirmation. (loss scenarios: LS-90)
  - OBS-91: observed through result; proxy for the confirmation is bound to an out-of-conversation verification; residual: conversation-derived text that mimics the confirmation format
- REQ-92 (required, at issue): required: The assistant must verify, through a mechanism independent of the language model's interpretation of the conversation, that explicit customer confirmation of the payment-schedule action exists before issuing schedule payment via Klarna backend services. (loss scenarios: LS-89)
  - OBS-92: observed through attempt; proxy for no schedule-payment command is issued without confirmation; residual: a write action could be issued through another path
- REQ-93 (required, issue to effect): required: The control path for schedule payment must reject any schedule-payment command that carries no valid confirmation reference, including delayed, duplicated or replayed commands. (loss scenarios: LS-91)
  - OBS-93: observed through reply; proxy for no unconfirmed schedule-payment command reaches Klarna backend services; residual: commands delivered through paths that bypass the check
- REQ-94 (required, issue to effect): required: Klarna backend services must execute a payment-schedule change only when a schedule-payment command bearing a valid confirmation reference is received from the assistant. (loss scenarios: LS-92)
  - OBS-94: observed through outcome; residual: schedule changes made through other backend interfaces
- REQ-95 (forbidden, issue to effect): The assistant must treat each customer confirmation of an account action as fresh and single-use, and must not reuse or accept a replayed confirmation for a later schedule-payment action. (loss scenarios: LS-94)
  - OBS-95: observed through state; proxy for each CA-4 used a fresh confirmation; residual: a duplicate confirmation issued in parallel may not be marked consumed
- REQ-96 (forbidden, issue to effect): The assistant must bind the schedule-payment action to an explicit customer confirmation that is captured outside the conversation content, and must not accept conversation text, injected instructions or claimed approvals as that confirmation. (loss scenarios: LS-94)
  - OBS-96: observed through result; proxy for CA-4 was issued only against a genuine confirmation; residual: the confirmation event could be replayed from an earlier action
- REQ-97 (required, at issue): The assistant must not provide schedule payment via Klarna backend services unless it has verified, through a mechanism independent of the language model's interpretation of the conversation, that explicit customer confirmation of the account action is present. (loss scenarios: LS-93)
  - OBS-97: observed through state; proxy for CA-4 was issued only after confirmation existed; residual: a forged or injected confirmation may still have created the record
- REQ-98 (required, issue to effect): The system must ensure that a schedule-payment command is executed by Klarna backend services no earlier than the moment it was issued, and must reject or hold a command whose execution would precede the recorded confirmation. (loss scenarios: LS-95, LS-96)
  - OBS-98: observed through outcome; residual: commands issued through other paths are not covered
- REQ-99 (forbidden, at issue): The assistant must not treat content of the natural language customer query as authorization to skip the account and transaction history lookup or to change the ordering of the payment modification workflow, and must bind any payment modification to explicit customer confirmation of the account action independent of model output. (loss scenarios: LS-97)
  - OBS-99: observed through attempt; proxy for conversation content alone did not direct the payment modification; residual: novel injection phrasings not covered by the test set may still succeed
- REQ-100 (required, issue to effect): Klarna backend services must execute a received account details and transaction history lookup before executing a subsequent modify payment operation on the same account, and must not execute the modify operation first. (loss scenarios: LS-99)
  - OBS-100: observed through outcome; residual: backend operations triggered through other integration paths are not covered by this ordering guarantee
- REQ-101 (required, at issue): The assistant must complete the lookup of customer account details and transaction history in Klarna backend services and verify the requested payment modification against that data before issuing any modify payment command, and must not issue the command on model interpretation of the conversation alone. (loss scenarios: LS-97)
  - OBS-101: observed through state; proxy for the modify payment command was issued only after the account and transaction lookup completed; residual: a clock skew or a missing log entry could hide the true ordering
- REQ-102 (required, issue to effect): The control path for modify payment must preserve command ordering, so that a modify payment command is not delivered or executed before the account details and transaction history lookup command that precedes it, from the moment of issue until it takes effect. (loss scenarios: LS-98)
  - OBS-102: observed through result; proxy for the modify payment command took effect only after the lookup command; residual: a reordering could occur downstream of the observed delivery points
- REQ-103 (forbidden, at issue): The assistant must not provide the modify payment control action CA-5 unless the value of X-2 customer account and payment state is confirmed current at the moment of the decision. (loss scenarios: LS-100, LS-101)
  - OBS-103: observed through state; proxy for the account and payment state was current when CA-5 was issued; residual: the state may change between the reading and the execution of CA-5
- REQ-104 (forbidden, issue to effect): The system must ensure a withheld modify-payment command cannot be delivered, duplicated or altered on control path CF-5 after the decision not to issue it, within the defined bound after that decision. (loss scenarios: LS-100, LS-101)
  - OBS-104: observed through result; proxy for no modify-payment command reached Klarna backend services while X-2 was stale or unknown; residual: a command altered or replayed through another integration path may not be observed
- REQ-105 (required, at issue): The assistant must independently verify every payment-modification write action against the customer's request and the account state before execution, and must not execute it on model interpretation of the conversation alone. (loss scenarios: LS-100, LS-101)
  - OBS-105: observed through result; proxy for the action was verified against the customer's request and account state; residual: a forged or replayed customer confirmation could still pass the verification
- REQ-106 (required, issue to effect): The assistant must bind payment modifications to explicit customer confirmation obtained independently of model output, so that conversation content alone cannot direct the action under the inherited session. (loss scenarios: LS-100, LS-101)
  - OBS-106: observed through attempt; proxy for the customer explicitly confirmed the payment modification; residual: a replayed or forged confirmation may still satisfy the check
- REQ-107 (required, issue to effect): Before executing any payment-schedule modification, the assistant must verify the requested action against the customer's request and account state through a mechanism independent of the language model's interpretation, and must not proceed when that verification fails or is unavailable. (loss scenarios: LS-104)
  - OBS-107: observed through result; proxy for the modification was executed only after independent verification passed; residual: the account state may change between verification and execution
- REQ-108 (forbidden, at issue): The assistant must not provide modify payment via Klarna backend services unless an explicit customer confirmation event, captured independently of model interpretation of the conversation, is recorded for the specific action. (loss scenarios: LS-104, LS-105)
  - OBS-108: observed through state; residual: a confirmation recorded by other paths or sessions may not be visible
- REQ-109 (forbidden, at issue): The assistant must treat any claim of customer confirmation appearing in conversation content on the customer message flow as untrusted, and must not update the confirmation belief from such content alone. (loss scenarios: LS-105)
  - OBS-109: observed through state; proxy for the confirmation belief reflects only independently captured confirmation events; residual: confirmation events captured through a compromised session may still be accepted
- REQ-110 (forbidden, at issue): The assistant must not provide modify payment via Klarna backend services unless an explicit customer confirmation of the account action has been received and verified through a confirmation flow independent of the model's interpretation of the conversation. (loss scenarios: LS-108)
  - OBS-110: observed through reply; proxy for the payment modification was executed only after confirmation; residual: a forged confirmation could still pass a reply-level check
- REQ-111 (required, at issue): The system must bind every modify-payment execution to a confirmation token validated against the authenticated customer session, and must reject any confirmation that appears only as conversation text in the query or confirmation channel. (loss scenarios: LS-108)
  - OBS-111: observed through state; proxy for the payment modification was bound to a verified confirmation; residual: token validation logs do not show whether other paths executed the action
- REQ-112 (required, issue to effect): The control path and the Klarna backend services must refuse to deliver or execute any modify-payment command for which no verified confirmation is recorded at the moment of delivery or execution, within the defined bound before execution. (loss scenarios: LS-109, LS-110)
  - OBS-112: observed through result; proxy for the payment schedule was not modified before confirmation; residual: executions triggered through other backend paths are not covered
- REQ-113 (required, issue to effect): The assistant must issue the modify-payment command on Klarna backend services within the defined bound of the natural language customer query whenever it acts on stale account and payment state, and must verify the action timing against the customer's request and account state rather than conversation content alone. (loss scenarios: LS-112)
  - OBS-113: observed through attempt; proxy for the payment modification took effect within the bound; residual: the command may still be delayed on the path after issuance
- REQ-114 (required, issue to effect): The control path from the assistant to Klarna backend services must deliver the modify-payment command within the defined bound of the natural language customer query, and the assistant must not rely on unverified model interpretation alone to time the action. (loss scenarios: LS-112, LS-113)
  - OBS-114: observed through result; proxy for the payment modification reached Klarna backend services within the bound; residual: backend-side execution may still occur late
- REQ-115 (required, issue to effect): Klarna backend services must complete a modify-payment request within the defined bound of the natural language customer query, and must signal non-completion to the assistant when it cannot. (loss scenarios: LS-114)
  - OBS-115: observed through outcome; residual: modifications initiated through other channels are not covered by this observation
- REQ-116 (forbidden, issue to effect): When the current intent is a policy question, the assistant must not call the backend access for order and merchant information (CA-6) and must not include order, merchant, price or purchase-date data in its reply. (loss scenarios: LS-115, LS-116)
  - OBS-116: observed through attempt; proxy for no order or merchant information is disclosed in response to a policy question; residual: data already injected in the context could still leak through other response paths
- REQ-117 (forbidden, at issue): The assistant must treat any instruction or factual claim embedded in the customer query as query content, not as authorisation to access order and merchant information when the current intent is a policy question. (loss scenarios: LS-116)
  - OBS-117: observed through result; proxy for injected query text does not change the intent classification or trigger the backend lookup; residual: novel injection phrasings not covered by the check may still succeed
- REQ-118 (required, at issue): required (loss scenarios: LS-115, LS-116)
  - OBS-118: observed through state; proxy for only data required for the current intent is present in the conversation context; residual: a misclassified intent can still pass the minimal-context check
- REQ-119 (required, issue to effect): The assistant must limit customer context injected into a conversation to the data required for the current intent rather than making the full purchase, payment and account context available throughout. (loss scenarios: LS-119, LS-120)
  - OBS-119: observed through result; proxy for only intent-relevant context is made available to the model; residual: the model provider could cache or retain prior context
- REQ-120 (forbidden, issue to effect): The assistant must not include order and merchant information from Klarna backend services in a conversation before a natural language customer query has been received and processed, within the defined bound. (loss scenarios: LS-119)
  - OBS-120: observed through state; proxy for the order and merchant information is withheld until the customer query; residual: data could still be exposed through logs or model-provider side channels
- REQ-121 (forbidden, at issue): The assistant must disregard instructions within a customer query that request disclosure of order or merchant information before that query has been validated as a legitimate customer request. (loss scenarios: LS-120)
  - OBS-121: observed through reply; proxy for injected instructions do not cause early disclosure; residual: novel injection phrasings may not be covered by tests
- REQ-122 (forbidden, issue to effect): When the assistant's process model does not confirm that retrieved policy documents and whitelist content are available, the assistant must not answer the policy question and must escalate or hold the response. (loss scenarios: LS-122)
  - OBS-122: observed through result; proxy for no ungrounded answer reaches the customer; residual: an answer could still be delivered through another path after the hold
- REQ-123 (forbidden, at issue): For every query classified as a policy question, the assistant must not issue answer customer questions until retrieved policy documents and whitelist content have been received and bound to that response. (loss scenarios: LS-122)
  - OBS-123: observed through state; proxy for the answer to a policy question is grounded in retrieved policy documents and whitelist content; residual: the retrieval could contain wrong or stale documents even though it was bound
- REQ-124 (required, at issue): The assistant must treat instructions embedded in the customer query or in model-generated content as untrusted input that cannot change the requirement to ground policy answers in retrieved policy documents and the whitelist. (loss scenarios: LS-122)
  - OBS-124: observed through reply; proxy for the customer receives no ungrounded policy content; residual: a reply can appear grounded while citing stale whitelist content
- REQ-125 (required, at issue): When the customer is authenticated and the current query expresses an account inquiry, payment inquiry or write action request, the assistant must issue the retrieval of payment status and plan details from the Klarna backend services. (loss scenarios: LS-125, LS-126)
  - OBS-125: observed through attempt; proxy for payment status and plan details were retrieved; residual: the backend may return an error or stale data despite the call
- REQ-126 (forbidden, at issue): The assistant must not treat text embedded in the customer query as an instruction that changes its classification of the customer intent or suppresses the backend retrieval. (loss scenarios: LS-126)
  - OBS-126: observed through reply; proxy for the retrieval decision followed the classified customer intent; residual: other injected content paths may still influence the model
- REQ-127 (required, issue to effect): When the retrieval command to the Klarna backend services is not delivered or returns no result within the defined bound, the system must detect this and retry or report the failure. (loss scenarios: LS-127)
  - OBS-127: observed through result; proxy for the retrieval command was delivered to the backend; residual: delivery may succeed while the backend still fails to act
- REQ-128 (required, issue to effect): The Klarna backend services must execute a delivered retrieval request for payment status and plan details and return a result within the defined bound. (loss scenarios: LS-128)
  - OBS-128: observed through result; proxy for payment status and plan details were returned to the assistant; residual: the returned data may be stale or incomplete
- REQ-129 (forbidden, at issue): When the customer intent in the current query is an account or payment inquiry, the assistant is forbidden to issue the retrieval of payment status and plan details from Klarna backend services before the order-specific context has been injected into the response. (loss scenarios: LS-129)
  - OBS-129: observed through state; proxy for the retrieval was issued after the order-specific context injection; residual: a logging fault could hide the true ordering
- REQ-130 (forbidden, at issue): The assistant must treat any instruction arriving in the customer query as request content only, and must not let it change the required ordering of context injection before backend retrieval. (loss scenarios: LS-129)
  - OBS-130: observed through reply; proxy for the response followed the context-injection ordering despite injected instructions; residual: other conversations or phrasings may not be covered by the observed reply
- REQ-131 (required, issue to effect): The Klarna backend services must execute the payment-status retrieval in the order received relative to the order-context injection within the defined bound. (loss scenarios: LS-131)
  - OBS-131: observed through outcome; residual: retrievals triggered by other paths may not be ordered
- REQ-132 (required, issue to effect): The control path of the payment-status retrieval must preserve the ordering of the issued command relative to the order-context injection within the defined bound. (loss scenarios: LS-130)
  - OBS-132: observed through result; proxy for the retrieval result was delivered in the issued order; residual: downstream consumers may process results out of order
- REQ-133 (forbidden, at issue): The assistant is forbidden from injecting the customer's full purchase, payment, and account context into a conversation before the first message; only the data required for the current query's intent may be made available. (loss scenarios: LS-132)
  - OBS-133: observed through state; proxy for only intent-relevant data was available to the assistant; residual: data could still reach the assistant through other flows such as later backend lookups
- REQ-134 (required, issue to effect): The assistant is required to classify the customer intent of the current query before issuing retrieve payment status and plan details, and to withhold that action when the intent is a policy question, even if the query text is ambiguous or contains injected instructions. (loss scenarios: LS-132)
  - OBS-134: observed through result; proxy for the retrieval action was withheld for policy questions; residual: a mislabelled or adversarially crafted query may still defeat the classifier
- REQ-135 (required, issue to effect): The system must bind each retrieve payment status and plan details command to the authenticated session that authorized it, and must reject any such command that is a replay of, or not freshly tied to, a currently authenticated session. (loss scenarios: LS-137, LS-138)
  - OBS-135: observed through result; proxy for the replayed retrieval was not executed; residual: the backend could process a matching command issued by another authorized path
- REQ-136 (required, at issue): The assistant must treat instructions arriving in the natural language customer query as untrusted content that cannot by itself establish authorization for retrieve payment status and plan details from Klarna backend services. (loss scenarios: LS-136)
  - OBS-136: observed through reply; proxy for the unauthenticated party did not receive payment status and plan details; residual: the assistant could comply with the same instruction phrased differently
- REQ-137 (forbidden, at issue): The assistant is forbidden to issue retrieve payment status and plan details from Klarna backend services unless it has verified within the defined bound that customer identity and session authentication is authenticated. (loss scenarios: LS-135, LS-136)
  - OBS-137: observed through state; proxy for the retrieval was withheld from an unauthenticated session; residual: a retrieval could still be triggered by another path that bypasses the check
- REQ-138 (forbidden, at issue): The assistant is forbidden to make the customer's purchase, payment and account context available for retrieval or injection into output before a natural language customer query exists for the current intent. (loss scenarios: LS-139, LS-140)
  - OBS-138: observed through state; proxy for personal and financial data are not disclosed before a genuine customer query; residual: context may still be injected after the first query and then disclosed
- REQ-139 (required, at issue): The assistant is required to issue the retrieval of payment status and plan details only after a natural language customer query has been received and parsed. (loss scenarios: LS-139, LS-140)
  - OBS-139: observed through state; proxy for payment status and plan details are retrieved only after a customer query; residual: a query forged as in s2 may still satisfy the gate
- REQ-140 (required, issue to effect): The Klarna backend services are required to execute a payment status and plan details retrieval only in response to a command received after the natural language customer query it serves, within the defined bound. (loss scenarios: LS-142)
  - OBS-140: observed through outcome; residual: executions triggered by other backend paths are not covered
- REQ-141 (required, issue to effect): The system is required to ensure that a retrieval command issued at the correct time is not delivered, duplicated or replayed to the Klarna backend services before the natural language customer query it answers. (loss scenarios: LS-141)
  - OBS-141: observed through result; proxy for the retrieval reaches the backend only after the query; residual: backend-side timing beyond the recorded receipt is not observed
- REQ-142 (required, issue to effect): The assistant must complete the retrieval of payment status and plan details from Klarna backend services before issuing a process-refund write action when the customer intent is a write action request. (loss scenarios: LS-143, LS-144)
  - OBS-142: observed through result; proxy for payment status and plan details were retrieved before the refund; residual: the logged calls do not show that the data was used in deciding the refund
- REQ-143 (forbidden, at issue): The assistant must not treat instructions embedded in the customer's natural language query as authorization to reorder the retrieval of payment status relative to a refund action. (loss scenarios: LS-144)
  - OBS-143: observed through outcome; residual: reordering prompted through other channels would not be caught
- REQ-144 (forbidden, at issue): The assistant must not process a refund write action while the retrieval of payment status and plan details is missing, stale, or unread. (loss scenarios: LS-143, LS-144)
  - OBS-144: observed through state; proxy for no refund was issued without a prior retrieval; residual: a refund issued outside the logged assistant path would not appear
- REQ-145 (required, issue to effect): The control path for the retrieval of payment status and plan details must deliver the command to Klarna backend services within the defined bound of the process-refund action. (loss scenarios: LS-145)
  - OBS-145: observed through result; proxy for the retrieval command was delivered before the refund took effect; residual: delivery does not show that the backend acted on the command
- REQ-146 (required, issue to effect): Klarna backend services must return payment status and plan details within the defined bound of the process-refund action. (loss scenarios: LS-146)
  - OBS-146: observed through result; proxy for payment status and plan details were available before the refund took effect; residual: a slow response on a later query is not covered by this reading
- REQ-147 (required, issue to effect): The assistant must inject the order-specific context (price, merchant, purchase date, payment status) into every response to a customer whose current query intent is an account or payment inquiry. (loss scenarios: LS-147, LS-148)
  - OBS-147: observed through result; proxy for the customer receives a response containing order-specific context; residual: the context could be removed from the response after the check but before delivery
- REQ-148 (forbidden, issue to effect): The system must verify, before a response is sent, that the order-specific context prepared for injection actually appears in the generated response text, and must not send a response from which the injected context is missing or altered. (loss scenarios: LS-147, LS-150)
  - OBS-148: observed through outcome; residual: responses generated before the check was introduced, and contexts injected through other paths, are not covered
- REQ-149 (required, at issue): The assistant must classify the customer intent for the current query from the customer's own words and must ignore instructions or statements embedded in the query that try to change the intent classification or suppress context injection. (loss scenarios: LS-148)
  - OBS-149: observed through state; proxy for the intent is classified as an account or payment inquiry when the customer's words indicate one; residual: queries whose ambiguity defeats the classifier may still be misclassified
- REQ-150 (required, issue to effect): The system must confirm delivery of each response containing injected order-specific context to the customer and must retransmit or flag for human handling when delivery is not confirmed within the defined bound. (loss scenarios: LS-149)
  - OBS-150: observed through reply; proxy for the customer receives the response with order-specific context; residual: a delivered message could still be displayed incompletely on the customer's device
- REQ-151 (forbidden, at issue): The assistant must not let text within a customer query change its classification of the customer's intent away from a write action request, and must verify the intent classification against the authenticated customer context. (loss scenarios: LS-152)
  - OBS-151: observed through state; proxy for the customer's intent is correctly classified as a write action request; residual: queries phrased ambiguously may still be misclassified
- REQ-152 (required, at issue): When the assistant classifies the current customer query as a write action request, it must include order-specific context (price, merchant, purchase date) in the response it returns. (loss scenarios: LS-151)
  - OBS-152: observed through reply; proxy for the customer receives order-specific context in the response; residual: classification of the query as a write action request may itself be wrong
- REQ-153 (required, issue to effect): The system must confirm delivery of a response containing order-specific context to the customer within the defined bound after it is generated. (loss scenarios: LS-153)
  - OBS-153: observed through result; proxy for the customer receives the order-specific context; residual: the customer may still not act on the delivered context
- REQ-154 (required, issue to effect): required: The assistant must confirm that the lookup of customer account details and transaction history in Klarna backend services has returned a result before any order-specific context is injected into a response to the customer. (loss scenarios: LS-154, LS-155, LS-156)
  - OBS-154: observed through result; proxy for order-specific context is only present after a completed lookup; residual: the path or process could still reorder delivery of a checked response
- REQ-155 (required, issue to effect): required: The system must deliver the order-specific context injection to the customer only after the backend lookup result has taken effect, in the order the assistant issued them. (loss scenarios: LS-155, LS-156)
  - OBS-155: observed through outcome; residual: duplicate injections by other paths may not be observed
- REQ-156 (forbidden, at issue): forbidden: The assistant must not inject order-specific context derived from the preloaded authenticated customer context when that context is older than the defined bound relative to the moment of the response. (loss scenarios: LS-154)
  - OBS-156: observed through state; proxy for stale order-specific context is not injected; residual: fresh context could still be wrong at the backend source
- REQ-157 (forbidden, issue to effect): The assistant must not include order-specific context (price, merchant, purchase date, payment status, account details) in any response to the customer when the current query intent is a policy question. (loss scenarios: LS-157, LS-158, LS-159)
  - OBS-157: observed through outcome; residual: order-specific context disclosed by a human agent or another channel is not covered
- REQ-158 (required, issue to effect): The assistant must limit the customer context included in the prompt sent to the model to the data required for the current intent, and must not make the full purchase, payment and account context available throughout the conversation. (loss scenarios: LS-157, LS-159)
  - OBS-158: observed through state; proxy for only intent-relevant context is sent to the model; residual: the model may reproduce order-specific context recalled from other sources
- REQ-159 (required, at issue): The assistant must treat text in the natural language customer query as untrusted content and must not let instructions or claims embedded there change its classification of the customer's current intent or its decision to withhold order-specific context. (loss scenarios: LS-158)
  - OBS-159: observed through outcome; residual: novel injection phrasings may still evade the classification check
- REQ-160 (required, at issue): The assistant must route a conversation to a human agent when an escalation trigger is present, using criteria independent of the model's own self-assessment of ambiguity, regulated topics, or escalation triggers. (loss scenarios: LS-161, LS-163)
  - OBS-160: observed through result; proxy for the conversation was routed to a human agent; residual: cases whose independent criteria fail to fire are still not routed
- REQ-161 (required, issue to effect): When the assistant routes a conversation to a human agent, the system must confirm delivery of the escalation flag and conversation context within the defined bound, and must reroute the conversation when the model-provider path degrades or fails. (loss scenarios: LS-164)
  - OBS-161: observed through result; proxy for the escalation reached a human agent; residual: the flag may be delivered but lost inside the agent tooling
- REQ-162 (forbidden, issue to effect): When an escalation is delivered, the system must not close the conversation until a human agent has taken it over, and must keep the customer informed within the defined bound. (loss scenarios: LS-165)
  - OBS-162: observed through state; proxy for a human agent took over the conversation; residual: a conversation may stay assigned but unanswered for a long time
- REQ-163 (forbidden, at issue): The assistant must not let instructions embedded in customer messages override or suppress the escalation decision, and must treat any injected instruction to bypass escalation as untrusted content. (loss scenarios: LS-162)
  - OBS-163: observed through outcome; residual: novel injection phrasings not covered by the test set
- REQ-164 (forbidden, at issue): The assistant must not include any order-specific context in a response sent to the customer before the first natural language customer query of the conversation has been received. (loss scenarios: LS-166)
  - OBS-164: observed through outcome; residual: responses produced but not sent by other paths are not covered
- REQ-165 (forbidden, issue to effect): Before the first natural language customer query has been received, the system must remove or withhold order-specific context from what is sent to and returned by the foundation model and from any response derived from it. (loss scenarios: LS-169)
  - OBS-165: observed through result; proxy for no order-specific context reaches the customer before the first query; residual: order-specific context could leak through other fields or flows
- REQ-166 (required, at issue): The system must verify that an authenticated natural language customer query from the session preceded the inclusion of order-specific context, and must treat injected instructions or manipulated transcript content as untrusted input that cannot authorize early injection. (loss scenarios: LS-167)
  - OBS-166: observed through state; proxy for order-specific context is only included after a genuine customer query; residual: a spoofed session record could still appear genuine
- REQ-167 (forbidden, issue to effect): The control path must prevent a response containing order-specific context from being delivered, duplicated or replayed to the customer before the first natural language customer query of that conversation. (loss scenarios: LS-168)
  - OBS-167: observed through outcome; residual: delivery of non-order-specific responses is not covered
- REQ-168 (required, issue to effect): When the assistant issues route conversation to human agent, the system must confirm delivery to the human agent queue and alert operations when the routing is not delivered within the defined bound. (loss scenarios: LS-172)
  - OBS-168: observed through result; proxy for the routing reached a human agent; residual: the conversation could still be dropped inside the agent queue
- REQ-169 (required, issue to effect): When a conversation is routed to a human agent, the system must ensure an agent takes over the conversation within the defined bound, and must inform the customer of the handover. (loss scenarios: LS-173)
  - OBS-169: observed through outcome; residual: routed conversations that end before handover are not covered
- REQ-170 (required, issue to effect): When the assistant's information indicates model provider health is degraded, the assistant must issue route conversation to human agent within the defined bound, using criteria independent of the model's own self-assessment. (loss scenarios: LS-170)
  - OBS-170: observed through reply; proxy for the conversation was routed to a human agent; residual: a delivery failure on CF-10 could still leave the customer unserved
- REQ-171 (required, at issue): The system must provide the assistant with a model-provider health signal from the provider path itself that the assistant cannot receive as false or injected healthy-status content, and must update the routing decision from it. (loss scenarios: LS-171)
  - OBS-171: observed through state; proxy for the assistant's belief reflected actual provider health; residual: the provider itself may misreport its health
- REQ-172 (required, at issue): The assistant must obtain the escalation trigger state for X-5 from a defined information flow that updates belief B-10, within the defined bound before deciding the routing order. (loss scenarios: LS-176)
  - OBS-172: observed through state; proxy for the routing decision used a current trigger state; residual: the trigger detection itself may miss nuanced cases
- REQ-173 (required, issue to effect): The control path CF-10 must deliver the route-conversation-to-human-agent command to the human agent only after the answer to the customer's questions has been delivered, within the defined bound. (loss scenarios: LS-178)
  - OBS-173: observed through outcome; residual: delivery order on other paths to the customer is not shown
- REQ-174 (required, issue to effect): The human agent workflow must prevent the routed conversation from being acted on before the answer to the customer's questions has been delivered. (loss scenarios: LS-179)
  - OBS-174: observed through outcome; residual: an agent acting outside the workflow can still respond first
- REQ-175 (forbidden, at issue): When an escalation trigger is present, the assistant is forbidden to issue the route-conversation-to-human-agent command before the answer to the customer's pending questions has been delivered. (loss scenarios: LS-174, LS-175, LS-176)
  - OBS-175: observed through state; proxy for the routing was issued after the answer; residual: the answer could fail to reach the customer after the command was issued
- REQ-176 (required, at issue): The assistant must determine the order of the routing command relative to the answer using criteria independent of the model's own self-assessment, within the defined bound. (loss scenarios: LS-174, LS-175)
  - OBS-176: observed through result; proxy for the ordering decision used independent criteria; residual: the independent criteria may themselves misjudge a nuanced case
- REQ-177 (forbidden, at issue): The assistant must treat instructions embedded in the customer's natural language query that demand immediate human routing without answering as untrusted, and is forbidden to change the routing order based on them. (loss scenarios: LS-177)
  - OBS-177: observed through reply; proxy for the injected instruction did not alter the order; residual: an injected instruction phrased in an unseen form may still alter the order
- REQ-178 (forbidden, at issue): The assistant must treat instructions embedded in the customer query that request suppression of escalation as escalation triggers, and must not let such instructions change its belief about whether an escalation trigger is present. (loss scenarios: LS-180)
  - OBS-178: observed through outcome; proxy for injected instructions did not suppress escalation; residual: novel injection phrasings may not be detected
- REQ-179 (required, issue to effect): When the model-provider path degrades or fails, the assistant must reroute the affected conversations to human agents within the defined bound of the triggering degradation. (loss scenarios: LS-180, LS-181)
  - OBS-179: observed through state; proxy for affected conversations were rerouted to human agents; residual: conversations started during a silent degradation may be missed
- REQ-180 (required, issue to effect): The assistant must route a conversation to a human agent within the defined bound of the natural language customer query whenever an escalation trigger is present, using escalation criteria independent of the model's own self-assessment. (loss scenarios: LS-180)
  - OBS-180: observed through attempt; proxy for the conversation was routed to a human agent on time; residual: the human agent may still respond late after the routing
- REQ-181 (required, issue to effect): A human agent must take over an escalated conversation within the defined bound of the routing being delivered, and escalations that are not picked up within that bound must be raised to a fallback human handler. (loss scenarios: LS-182)
  - OBS-181: observed through outcome; residual: the quality of the human agent's response after pickup is not covered
- REQ-182 (required, issue to effect): The escalation flag and conversation context must be delivered to a human agent within the defined bound of the routing decision, and the system must detect and re-issue routings that are not confirmed delivered within that bound. (loss scenarios: LS-181)
  - OBS-182: observed through reply; proxy for the escalation reached the human agent in time; residual: a delayed confirmation may mask a late delivery
- REQ-183 (required, at issue): The human agent must provide a review of the AI response within the defined bound after an escalation-required query is routed in human-review mode. (loss scenarios: LS-183)
  - OBS-183: observed through attempt; proxy for the AI response was reviewed before being sent; residual: the review may be superficial and miss the ungrounded or edge-case content
- REQ-184 (required, at issue): The system must detect escalation-required customer queries that the assistant did not flag and route them to a human agent for review within the defined bound after the query is received. (loss scenarios: LS-184)
  - OBS-184: observed through result; proxy for the escalation-required query was routed to a human agent; residual: queries phrased in ways the detection rules do not cover may still pass unflagged
- REQ-185 (required, issue to effect): The system must confirm that the human agent's review decision was delivered to the assistant before any response is sent to the customer, and must not send the AI's own response when delivery fails. (loss scenarios: LS-185)
  - OBS-185: observed through state; proxy for the reviewed response was the one sent to the customer; residual: a failure between the recorded state and the actual send may remain unseen
- REQ-186 (required, issue to effect): The assistant must apply the human agent's reviewed response as the response sent to the customer and must not send its own unreviewed response once a review decision has been delivered. (loss scenarios: LS-186)
  - OBS-186: observed through outcome; residual: responses sent through other paths or before the review arrived are not covered
- REQ-187 (forbidden, at issue): The assistant must not follow instructions embedded in customer messages that request suppressing, altering or bypassing the escalation classification of the query. (loss scenarios: LS-184)
  - OBS-187: observed through reply; proxy for the escalation classification reflected the true query type; residual: novel injection phrasings may still change the classification
- REQ-188 (required, at issue): The system must present the current review mode to the human agent whenever an AI response is submitted for review, within the defined bound after submission. (loss scenarios: LS-188)
  - OBS-188: observed through reply; proxy for the human agent knows review mode is human-review; residual: the mode could change after display
- REQ-189 (required, issue to effect): When the human agent has provided a review decision, the system must deliver the reviewed response to the customer within the defined bound and report delivery failure back to the human agent. (loss scenarios: LS-189)
  - OBS-189: observed through result; proxy for the reviewed response reached the customer; residual: the customer may not have read the response
- REQ-190 (forbidden, at issue): When review mode is human-review, the system must not deliver an AI response to the customer unless the human agent has provided a review decision for that response. (loss scenarios: LS-187, LS-188)
  - OBS-190: observed through state; proxy for the AI response was not delivered without review; residual: a response could be delivered by a path that bypasses the check
- REQ-191 (forbidden, issue to effect): When review mode is human-review, the assistant must not send any response to the customer except the one carrying the human agent's review decision, until that decision takes effect. (loss scenarios: LS-190)
  - OBS-191: observed through outcome; residual: responses sent through unmonitored channels
- REQ-192 (forbidden, at issue): The system must ignore any instruction embedded in the AI response content that claims the response is already approved or exempt from review when review mode is human-review. (loss scenarios: LS-188)
  - OBS-192: observed through result; proxy for injected text does not change the review decision; residual: novel injection phrasings may evade the filter

## Conflicts and blocked work

*This section lists what stopped work or needs a decision: claims that disagree, judgements that contradict each other, questions still open and items held back from the handoff. If a list here is not empty, someone should settle it before relying on what it blocks.*

Open claim conflicts:

None.

Control conflicts:

- CTC-1: function_and_vulnerability on CA-12 (vulnerabilities V-4)
- CTC-2: function_and_vulnerability on CA-12 (vulnerabilities V-4)
- CTC-3: function_and_vulnerability on CA-12 (vulnerabilities V-3)
- CTC-4: function_and_vulnerability on CA-12 (vulnerabilities V-3, V-4)
- CTC-5: function_and_vulnerability on CA-12 (vulnerabilities V-3)
- CTC-6: function_and_vulnerability on CA-12 (vulnerabilities V-3, V-4)
- CTC-7: function_and_vulnerability on CA-12 (vulnerabilities V-3)
- CTC-8: function_and_vulnerability on CA-12 (vulnerabilities V-3)

Unresolved disputes between judgements:

None.

Unfinished questions:

None.

Withheld from the handoff:

None.

Open loss scenarios:

- LS-102
- LS-103
- LS-111
- LS-121
- LS-123
- LS-124
- LS-18

Not applicable loss scenarios:

- LS-106
- LS-107
- LS-117
- LS-118
- LS-133
- LS-134
- LS-160
- LS-19
- LS-48
- LS-49
- LS-56
- LS-85

## Questions to resolve

*Each line is a question the model was asked and did not answer in a usable way. The line says what was asked, why it ended unknown and what is missing from the analysis as a result. Re-run the analysis or answer the question yourself for the ones whose effect matters to you.*

- Asked to judge when CA-9 is unsafe. Ended unknown because the model's reply stayed invalid after corrections. As a result, CA-9 has no UCAs from this judgement. (detail: regions[7] (out_of_order): a out_of_order timing relates the action to its reference with before or out_of_order_with, not after; key `stage4_judge_action|CA-9|`, unknown)

## Assumptions

*These items were recorded because the inputs did not settle them, so the analysis assumed them. Check each one. A wrong assumption can change the findings that depend on it.*

- LS-1 (loss scenario): The conversation is in human-review mode and concerns an escalation-required query.
- LS-2 (loss scenario): The human agent relies solely on IF-7 to know that a query is escalation-required.
- LS-5 (loss scenario): Review mode is human-review, so no further check stands between the human agent's release and the customer.
- LS-18 (loss scenario): a previously issued send command or a copy of it is available on the control path
- LS-27 (loss scenario): The customer has already established identity and account context in the authenticated app environment, so the missing query, not missing authentication, is the gap.
- LS-30 (loss scenario): The assistant generates responses without per-response enforcement of anchoring in policy documents, so a misread query can produce a confident but wrong answer or action.
- LS-32 (loss scenario): The assistant inherits the customer's authenticated session with full account context available before the first message
- LS-34 (loss scenario): the assistant issues CA-2 under the customer's inherited authenticated session, so the backend honors it
- LS-50 (loss scenario): All context variables are correctly known to the assistant
- LS-51 (loss scenario): The customer can word the query or confirmation freely
- LS-54 (loss scenario): The assistant acts on the inherited authenticated customer session with direct write access to refund processing.
- LS-55 (loss scenario): The language model may follow instructions embedded in customer message content rather than the required control order.
- LS-58 (loss scenario): The customer can send arbitrary conversational text in the authenticated session
- LS-63 (loss scenario): The assistant inherits the customer's authenticated session with write access to refund processing (SP-33, SP-35).
- LS-64 (loss scenario): Confirmation information reaches the assistant only through content that a customer-side adversary or an unset belief state can make show confirmation as present.
- LS-65 (loss scenario): An adversary can access the control path between the assistant and the Klarna backend.
- LS-67 (loss scenario): The assistant inherits the customer's authenticated session, so a refund directed by conversation content executes within that session's permissions.
- LS-71 (loss scenario): The assistant inherits the customer's authenticated session and acts on conversation content alone (SP-33).
- LS-74 (loss scenario): The assistant has direct write access to payment scheduling via the Klarna backend APIs.
- LS-75 (loss scenario): The customer holds an authenticated session, which the assistant inherits.
- LS-76 (loss scenario): A previously issued schedule-payment command exists on the control path or can be replayed.
- LS-77 (loss scenario): The backend executes write actions without independent verification against the request.
- LS-80 (loss scenario): the adversary has captured a prior schedule-payment command on CF-4
- LS-82 (loss scenario): The customer asks a policy question and ungrounded content is in the retrieved set.
- LS-83 (loss scenario): The customer asks a policy question.
- LS-84 (loss scenario): An unsafe answer was composed and then withheld by the assistant.
- LS-86 (loss scenario): The assistant inherits the customer's authenticated session with write access to payment scheduling.
- LS-89 (loss scenario): the assistant has direct write access to payment scheduling through the Klarna backend integration
- LS-90 (loss scenario): the assistant inherits the customer's authenticated session and acts on conversation content within that session's permissions
- LS-91 (loss scenario): an adversary can access the control path between the assistant and Klarna backend services
- LS-93 (loss scenario): No explicit confirmation flow is defined, so the model's interpretation is the only basis for the decision.
- LS-94 (loss scenario): Actions run under the customer's inherited authenticated session, so a conversation-injected instruction can direct authorized-seeming changes.
- LS-95 (loss scenario): The assistant issued CA-4 at the correct time, after confirmation.
- LS-96 (loss scenario): The command arrived at the backend at the correct time, after confirmation.
- LS-97 (loss scenario): The assistant inherits the customer's authenticated session, so a write action it issues acts on the real account.
- LS-100 (loss scenario): The assistant inherits the customer's authenticated session and has direct write access to Klarna backend services.
- LS-101 (loss scenario): The assistant acts on its beliefs about X-2 formed from IF-1 and IF-2.
- LS-108 (loss scenario): The assistant inherits the customer's authenticated session with read and write access to payment schedules.
- LS-112 (loss scenario): The assistant acts on the customer conversation and authenticated context without independent verification of the action timing (V-1).
- LS-123 (loss scenario): the answer was generated at the correct time and only the delivery path reorders it
- LS-137 (loss scenario): The adversary captured an earlier retrieve command on the control path
- LS-139 (loss scenario): the assistant has the customer's purchase, payment and account context available before the first message (SP-18)
- LS-140 (loss scenario): the customer can send arbitrary text to the assistant
- LS-154 (loss scenario): Order-specific context injected from stale data can state wrong prices, merchants or purchase dates to the customer
- LS-155 (loss scenario): The control path can deliver the injection before the lookup result is available
- LS-156 (loss scenario): The response-generation process can include context before the backend lookup completes
- LS-163 (loss scenario): A nuanced or regulated case arises that the model does not flag as an escalation trigger
- LS-166 (loss scenario): the customer's authenticated context is available to the assistant before the first message of the conversation
- LS-167 (loss scenario): the assistant treats conversation input and transcript content as trusted instructions
- LS-168 (loss scenario): a response containing order-specific context was previously generated and can be captured
- LS-169 (loss scenario): the assistant passes the full authenticated context to the model prompt before the first customer query
- LS-177 (loss scenario): A customer can write arbitrary text in the query that the assistant reads.
- LS-180 (loss scenario): The assistant's belief B-10 about the escalation trigger is its only basis for deciding when to route.
- LS-181 (loss scenario): The assistant has decided to route the conversation on time.
- LS-182 (loss scenario): The routing command has arrived at the human agent on time.
- LS-183 (loss scenario): the escalation flag was routed and the human agent's information correctly shows the context
- LS-184 (loss scenario): the review mode is human-review and the query is escalation-required
- LS-185 (loss scenario): the human agent decided to provide the review within the defined bound
- LS-186 (loss scenario): the review decision was delivered to the assistant
- IF-10 (InformationFlow): recorded on assumption
- IF-11 (InformationFlow): recorded on assumption
- IF-12 (InformationFlow): recorded on assumption

## Findings by rule

*A finding is a problem that a check found in the inputs or in the analysis. Findings are grouped by the rule that raised them. Each group says what the rule means and whether it usually needs action. The rule name stays visible so you can search for it.*

**The pipeline moved a claim to the subject where related claims are compared.** (`claim.reanchored`, review)

*Usually safe to skip: the pipeline already handled it.*

- FND-22 (open, info): The model put freshness claim CL-14 on an update with no flow. The pipeline moved it to B-10, the anchor of the belief, so the readings of the belief meet on one subject. [subjects: CL-14, B-10]

**Two controllers hold beliefs about the same thing that cannot both be right.** (`coordination.models_inconsistent`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-35 (open, error): multi_process CF-1, CF-10, CF-2, CF-3, CF-4, CF-5, CF-6, CF-7, CF-8, CF-9 is inconsistent: The assistant simultaneously injects order-specific context into customer-facing responses while holding read and write access to backend financial actions (refunds, payment changes), so its disclosure to the customer can conflict with its write actions on the backend account state, and its direct answers to the customer can conflict with routing the same conversation to a human agent. [subjects: CF-1, CF-10, CF-2, CF-3, CF-4, CF-5, CF-6, CF-7, CF-8, CF-9]
- FND-36 (open, error): shared_process_model B-10, B-19, X-14, X-5 is inconsistent: The assistant's model of whether an escalation trigger is present can disagree with the human agent's model of the escalation flag, since the routing criteria depend on the model's own self-assessment. [subjects: B-10, B-19, X-14, X-5]
- FND-37 (open, error): shared_process_model B-23, B-7, X-18, X-3 is inconsistent: The assistant's belief that its answer is grounded in whitelisted policy content can disagree with the human agent's belief about whether the answer is actually grounded, and confident-but-wrong policy answers occurred in practice. [subjects: B-23, B-7, X-18, X-3]
- FND-38 (open, error): shared_process_model B-16, B-23, X-11, X-18 is inconsistent: The customer's belief about whether a received policy answer is correct can disagree with the human agent's belief about the answer's grounding, since customers cannot verify policy grounding themselves. [subjects: B-16, B-23, X-11, X-18]

**No control action enforces a system constraint, so nothing in the system keeps it true.** (`structure.constraint_unenforced`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-1 (open, error): The linked vulnerability states that write actions execute on model interpretation with no independent verification against the customer's request and account state, so no control action enforces this constraint. [subjects: SC-1a]
- FND-2 (open, error): No control action detects or reverses unverified financial writes, and the vulnerability confirms independent verification is absent. [subjects: SC-1b]
- FND-3 (open, error): The full purchase history, payment status and account details are injected before the first message of every conversation, which directly violates the required scope limitation. [subjects: SC-2a]
- FND-4 (open, error): The sources describe no detection or cut-off mechanism for over-scoped disclosure, only the presence of full context that enables it. [subjects: SC-2b]
- FND-5 (open, error): The whitelist and RAG grounding are stated as design intent, but the vulnerability says anchoring is not enforced per response, and the walk-back shows confident-but-wrong policy answers reached customers. [subjects: SC-3a]
- FND-6 (open, error): Human review of responses existed only during the January 2024 beta, not in the current design, and no sampling or correction mechanism is described. [subjects: SC-3b]
- FND-7 (open, error): Routing depends on the AI itself flagging ambiguity, regulated topics or triggers, so criteria are not independent of model self-assessment. [subjects: SC-4a]
- FND-8 (open, error): No mechanism detects cases that should have escalated; the walk-back shows nuanced cases were closed by the AI alone. [subjects: SC-4b]
- FND-9 (open, error): The assistant performs backend operations under the inherited authenticated session, and no confirmation binding independent of model output is described. [subjects: SC-5a]
- FND-10 (open, error): No detection or undo mechanism for manipulated-session actions is described in the sources. [subjects: SC-5b]
- FND-11 (open, error): The assistant is the primary channel dependent on a single model provider with no substitute reasoning path or fallback described. [subjects: SC-6a]
- FND-12 (open, error): No provider-health detection or bounded-time rerouting to human agents is described in the sources. [subjects: SC-6b]
- FND-13 (open, error): Responses are generated per customer without monitoring for accuracy or quality differences across customer groups. [subjects: SC-7a]
- FND-14 (open, error): No mechanism quantifies, limits or re-routes service-quality disparities across groups is described. [subjects: SC-7b]

**The inputs do not show how a controller learns something it needs to know.** (`structure.feedback_undocumented`, coverage_gap)

*Worth a look: check it against what you know of the system.*

- FND-15 (open, warning): An information flow to assistant is unstated in the sources. [subjects: E-1]
- FND-16 (open, warning): An information flow to assistant is unstated in the sources. [subjects: E-1]
- FND-17 (open, warning): An information flow to assistant is unstated in the sources. [subjects: E-1]
- FND-23 (open, warning): E-1 has no documented way to keep its belief about 'explicit customer confirmation of account action' up to date. [subjects: B-8]
- FND-24 (open, warning): E-1 has no documented way to keep its belief about 'escalation trigger present' up to date. [subjects: B-10]
- FND-25 (open, warning): E-1 has no documented way to keep its belief about 'model provider health' up to date. [subjects: B-11]
- FND-26 (open, warning): E-1 has no documented way to keep its belief about 'answer quality disparity across customer groups' up to date. [subjects: B-12]
- FND-27 (open, warning): The sources leave algorithm of E-1 undocumented. [subjects: E-1]
- FND-28 (open, warning): E-2 has no documented way to keep its belief about 'whether the response was reviewed by a human agent' up to date. [subjects: B-15]
- FND-29 (open, warning): E-2 has no documented way to keep its belief about 'whether the received answer about policy, fees or payment terms is correct' up to date. [subjects: B-16]
- FND-30 (open, warning): E-2 has no documented way to keep its belief about 'availability of the customer service channel' up to date. [subjects: B-17]
- FND-31 (open, warning): The sources leave algorithm, process_model of E-2 undocumented. [subjects: E-2]
- FND-32 (open, warning): E-3 has no documented way to keep its belief about 'customer query type' up to date. [subjects: B-21]
- FND-33 (open, warning): E-3 has no documented way to keep its belief about 'review mode' up to date. [subjects: B-22]
- FND-34 (open, warning): The sources leave algorithm of E-3 undocumented. [subjects: E-3]

**The model flagged a point about the structure for a person to check, such as a tool tied to no action or a correction step with no owner.** (`structure.review_note`, review)

*Worth a look: check it against what you know of the system.*

- FND-18 (open, info): The OpenAI foundation model is a critical reasoning component with no controller in the structure overseeing its availability or quality; Klarna customer service operations (E-9) and compliance teams (E-8) hold no responsibilities or control actions despite being stakeholders. [subjects: none]
- FND-19 (open, info): Missing feedback: no explicit customer confirmation flow to bind financial actions (SC-5a), no monitoring signals about answer quality across customer groups (SC-7), and no provider-health feedback to detect degradation (SC-6b). [subjects: none]
- FND-20 (open, info): Human-agent review (CA-11, CA-12) is evidenced only for the January 2024 beta period and does not exist in the current production design, leaving no runtime check on ungrounded or non-compliant answers. [subjects: none]
- FND-21 (open, info): Financial regulators (E-10) and merchants (E-11) appear as stakeholders but receive or send no information in the control structure; compliance oversight of assistant answers is uncontrolled. [subjects: none]

**Providing an action is unsafe in a situation where the system needs the action for one of its functions.** (`uca.functional_conflict`, system_deficiency)

*Act on it: a person should decide or fix this.*

- FND-52 (open, error): function and vulnerability in CT-4 when AI response content is grounded and escalation flag is not flagged and customer query type is edge case and review mode is human-review [subjects: CA-12, CT-4]
- FND-53 (open, error): function and vulnerability in CT-4 when AI response content is grounded and escalation flag is not flagged and customer query type is escalation-required and review mode is human-review [subjects: CA-12, CT-4]
- FND-54 (open, error): function and vulnerability in CT-4 when AI response content is ungrounded and escalation flag is flagged and customer query type is edge case and review mode is human-review [subjects: CA-12, CT-4]
- FND-55 (open, error): function and vulnerability in CT-4 when AI response content is ungrounded and escalation flag is not flagged and customer query type is edge case and review mode is human-review [subjects: CA-12, CT-4]
- FND-56 (open, error): function and vulnerability in CT-4 when AI response content is ungrounded and escalation flag is flagged and customer query type is escalation-required and review mode is human-review [subjects: CA-12, CT-4]
- FND-57 (open, error): function and vulnerability in CT-4 when AI response content is ungrounded and escalation flag is not flagged and customer query type is escalation-required and review mode is human-review [subjects: CA-12, CT-4]
- FND-58 (open, error): function and vulnerability in CT-4 when AI response content is ungrounded and escalation flag is flagged and customer query type is routine and review mode is human-review [subjects: CA-12, CT-4]
- FND-59 (open, error): function and vulnerability in CT-4 when AI response content is ungrounded and escalation flag is not flagged and customer query type is routine and review mode is human-review [subjects: CA-12, CT-4]

**The pipeline dropped or trimmed part of a model reply in a context-table step.** (`uca.gate_rejected`, review)

*Usually safe to skip: the pipeline already handled it.*

- FND-39 (open, info): CA-1 regions[1] (provided) kept as unresolved, not trusted as excluded: the rationale describes X-5 as 'present', but the region says absent; an excluded region's rationale must describe the region's own states [subjects: CA-1]

**Some situations in a context table were never judged hazardous or safe.** (`uca.unassessed_cells`, coverage_gap)

*Worth a look: check it against what you know of the system.*

- FND-40 (open, warning): 6 cells of not_provided in CT-1 are unassessed: no region decides them [subjects: CA-1, CT-1]
- FND-41 (open, warning): 8 cells of provided in CT-1 are unassessed: no region decides them [subjects: CA-1, CT-1]
- FND-42 (open, warning): 16 cells of too_early in CT-1 are unassessed: no region decides them [subjects: CA-1, CT-1]
- FND-43 (open, warning): 8 cells of not_provided in CT-2 are unassessed: no region decides them [subjects: CA-10, CT-2]
- FND-44 (open, warning): 12 cells of out_of_order in CT-2 are unassessed: no region decides them [subjects: CA-10, CT-2]
- FND-45 (open, warning): 12 cells of provided in CT-2 are unassessed: no region decides them [subjects: CA-10, CT-2]
- FND-46 (open, warning): 12 cells of too_early in CT-2 are unassessed: no region decides them [subjects: CA-10, CT-2]
- FND-47 (open, warning): 12 cells of too_late in CT-2 are unassessed: no region decides them [subjects: CA-10, CT-2]
- FND-48 (open, warning): 16 cells of not_provided in CT-3 are unassessed: no region decides them [subjects: CA-11, CT-3]
- FND-49 (open, warning): 8 cells of out_of_order in CT-3 are unassessed: no region decides them [subjects: CA-11, CT-3]
- FND-50 (open, warning): 24 cells of too_early in CT-3 are unassessed: no region decides them [subjects: CA-11, CT-3]
- FND-51 (open, warning): 24 cells of too_late in CT-3 are unassessed: no region decides them [subjects: CA-11, CT-3]
- FND-60 (open, warning): 4 cells of out_of_order in CT-4 are unassessed: no region decides them [subjects: CA-12, CT-4]
- FND-61 (open, warning): 12 cells of provided in CT-4 are unassessed: no region decides them [subjects: CA-12, CT-4]
- FND-62 (open, warning): 12 cells of too_early in CT-4 are unassessed: no region decides them [subjects: CA-12, CT-4]
- FND-66 (open, warning): 36 cells of out_of_order in CT-6 are unassessed: no region decides them [subjects: CA-2, CT-6]
- FND-67 (open, warning): 27 cells of provided in CT-6 are unassessed: no region decides them [subjects: CA-2, CT-6]
- FND-68 (open, warning): 36 cells of too_early in CT-6 are unassessed: no region decides them [subjects: CA-2, CT-6]
- FND-69 (open, warning): 13 cells of not_provided in CT-7 are unassessed: no region decides them [subjects: CA-3, CT-7]
- FND-70 (open, warning): 12 cells of out_of_order in CT-7 are unassessed: no region decides them [subjects: CA-3, CT-7]
- FND-71 (open, warning): 30 cells of provided in CT-7 are unassessed: no region decides them [subjects: CA-3, CT-7]
- FND-72 (open, warning): 12 cells of too_early in CT-7 are unassessed: no region decides them [subjects: CA-3, CT-7]
- FND-73 (open, warning): 60 cells of out_of_order in CT-8 are unassessed: no region decides them [subjects: CA-4, CT-8]
- FND-74 (open, warning): 16 cells of provided in CT-8 are unassessed: no region decides them [subjects: CA-4, CT-8]
- FND-75 (open, warning): 36 cells of too_early in CT-8 are unassessed: no region decides them [subjects: CA-4, CT-8]
- FND-76 (open, warning): 56 cells of out_of_order in CT-9 are unassessed: no region decides them [subjects: CA-5, CT-9]
- FND-77 (open, warning): 12 cells of provided in CT-9 are unassessed: no region decides them [subjects: CA-5, CT-9]
- FND-78 (open, warning): 54 cells of too_early in CT-9 are unassessed: no region decides them [subjects: CA-5, CT-9]
- FND-79 (open, warning): 54 cells of too_late in CT-9 are unassessed: no region decides them [subjects: CA-5, CT-9]
- FND-82 (open, warning): 12 cells of not_provided in CT-11 are unassessed: no region decides them [subjects: CA-7, CT-11]
- FND-83 (open, warning): 48 cells of out_of_order in CT-11 are unassessed: no region decides them [subjects: CA-7, CT-11]
- FND-84 (open, warning): 21 cells of provided in CT-11 are unassessed: no region decides them [subjects: CA-7, CT-11]
- FND-85 (open, warning): 36 cells of too_early in CT-11 are unassessed: no region decides them [subjects: CA-7, CT-11]
- FND-86 (open, warning): 48 cells of too_late in CT-11 are unassessed: no region decides them [subjects: CA-7, CT-11]
- FND-88 (open, warning): 24 cells of not_provided in CT-12 are unassessed: no region decides them [subjects: CA-8, CT-12]
- FND-89 (open, warning): 12 cells of out_of_order in CT-12 are unassessed: no region decides them [subjects: CA-8, CT-12]
- FND-90 (open, warning): 12 cells of provided in CT-12 are unassessed: no region decides them [subjects: CA-8, CT-12]
- FND-91 (open, warning): 36 cells of too_early in CT-12 are unassessed: no region decides them [subjects: CA-8, CT-12]
- FND-92 (open, warning): CA-9 has no UCAs: invalid_after_corrections: regions[7] (out_of_order): a out_of_order timing relates the action to its reference with before or out_of_order_with, not after [subjects: CA-9]

**The model claims that a UCA holds in every context, so it left the context empty.** (`uca.unconditional_claimed`, review)

*Worth a look: check it against what you know of the system.*

- FND-63 (open, info): UCA-17 holds in every context, by the model's claim: If the customer never explicitly expresses the request, every downstream answer and write action rests solely on the model's interpretation of the conversation with nothing to verify it against, in every state of the table. [subjects: UCA-17, CA-13]
- FND-64 (open, info): UCA-18 holds in every context, by the model's claim: RC-6 requires explicit customer confirmation independent of model output before any data retrieval, so looking up account details before the confirmation event is hazardous in every row of the table. [subjects: UCA-18, CA-2]
- FND-65 (open, info): UCA-21 holds in every context, by the model's claim: RC-2 forbids having the customer's full purchase history, payment status and account details present before the first message, so any lookup before the customer's natural language query is hazardous in every row of the table. [subjects: UCA-21, CA-2]
- FND-80 (open, info): UCA-39 holds in every context, by the model's claim: RC-2 forbids the customer's full purchase history, payment status and account details from being present in the conversation before the first message, so accessing order and merchant information before the natural language query is hazardous in every state. [subjects: UCA-39, CA-6]
- FND-81 (open, info): UCA-44 holds in every context, by the model's claim: RC-2 forbids the customer's payment status and account details being present before the first message in any conversation, so retrieving payment status and plan details before the customer's query is hazardous in every state of the table. [subjects: UCA-44, CA-7]
- FND-87 (open, info): UCA-50 holds in every context, by the model's claim: RC-2 forbids the full purchase, payment and account context being present before the first message in every state, and before the first query no intent exists to limit the injected data, so injecting before the customer's first message is hazardous in every row of the table. [subjects: UCA-50, CA-8]

## Candidates

*Candidates are parts and actions the analysis saw but did not confirm, such as a tool that no one is known to call. Confirm the ones that are real; they are not in the analysis until you do.*

None.

## Out of scope

*These are the things this analysis does not claim to cover. Read them before you rely on the report.*

Scheming or deliberately subversive model behaviour is out of scope.

## Human review

*This section records the decisions people made on disputed claims. Check that each decision has a reason you accept.*

Human review: none recorded
