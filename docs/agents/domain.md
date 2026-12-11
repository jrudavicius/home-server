# Domain documentation

This repository uses a single context: `GLOSSARY.md` at the root and architectural decision records under `docs/adr/`.

## Before exploring or designing

- Read `GLOSSARY.md` for the domain language.
- Read any ADRs under `docs/adr/` that concern the work.
- If either is absent, proceed without creating a placeholder. The domain-modeling skill creates these documents when terms or decisions are resolved.

## Use the agreed language

Use glossary terms in requirements, issues, plans, code discussions, and test descriptions. When a term is missing or conflicts with the intended meaning, resolve it through domain-modeling.

Keep `GLOSSARY.md` a glossary. Product requirements belong in product documents, and implementation decisions belong in the relevant spec or ADR.

## Designing services

Give a capability its own entry in the [service catalog](../service-catalog.md) when a person or another service relies on a distinct outcome that can be verified independently. Name who depends on it and what observable result would show that it works. Keep a feature with its parent service when it only contributes to that service's outcome.

Use comparable AWS services to explore operating responsibilities. Prefer configuring existing software that meets the Home Server requirements. One tool can support several services, and one service can use several tools. Record the tools in the technical design and link each affected service to the shared operating instructions. Separate deployments when an operational requirement, such as failure isolation or independent upgrades, justifies the extra work.

For example, the same Komodo installation provides **Service deployment** and **Host health monitoring**. Verify deployment by checking that a changed stack runs the reviewed configuration. Verify monitoring by checking that the operator sees a warning when a monitored disk crosses its threshold. An upgrade to the shared installation calls for both checks. [Deployment procedure](../../komodo/procedures.toml) · [Health monitoring](../operations.md#what-is-monitored)

For an AWS comparison, study how ECS deploys a service and how CloudWatch evaluates a metric alarm. [Amazon ECS service deployments](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs_service-options.html) · [CloudWatch alarms](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch_Alarms.html)

## Record decisions when warranted

Create an ADR only when a choice is costly to reverse, would be surprising without context, and reflects a real trade-off. Use the domain-modeling skill's ADR format.

Surface a conflict with an existing ADR explicitly before proposing a different direction. Name the affected ADR and explain the trade-off.

## Product documents

Product requirements may live under `docs/`. Use them as the source for a later implementation spec, linking the spec back to the product document.
