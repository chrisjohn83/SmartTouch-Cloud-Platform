content-type: reference
persona: [developer]
task: [api-reference]
product: [smarttouch-cloud]
difficulty: intermediate
status: draft
version: "1.0"
platform-version: "1.x"
last-reviewed: "2026-12-18"
tags: []
sequence: 1
part-of: api-reference
related: []

ai-retrieval-questions:
  - "What are the parameters for <endpoint-or-command>?"
  - "What does <endpoint-or-command> return?"

owner: developer-experience-team
reviewer: tech-writing-guild
review-cadence: quarterly
ai-generated: true
---

# <Resource or CLI command name>

<Concise factual summary of what this resource or command provides. Zero narrative fluff.>

## Syntax or endpoint

```http
<METHOD> /v1/<resource>
```

## Parameters

| Parameter | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `<param_name>` | `string` | Yes | <Purpose, constraints, and default behavior.> |

## Response codes

| Status code | Meaning |
| :--- | :--- |
| `200` | <Success condition.> |
| `400` | <Client validation error.> |
| `401` | <Authentication failure.> |
