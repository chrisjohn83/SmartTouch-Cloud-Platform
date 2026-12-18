---
persona: [platform-engineer, technical-writer]
task: [documentation, governance, ai-authoring]
product: [smarttouch-cloud]
difficulty: intermediate
status: published
version: "1.0"
platform-version: "1.x"
last-reviewed: "2026-09-22"
locale: en-US
translation-status: source
translated-from: ""
accessibility:
  reviewed: true
  images-have-alt-text: true
  color-independent: true
  has-text-diagrams: true
tags: [ai-authoring, user-guide, platform-engineering, madcap-flare, governance]
related:
  - docs/developers/observability/index.md
  - docs/developers/deploy-release/index.md
  - docs/developers/troubleshooting/index.md
ai-retrieval-questions:
  - "How is AI used to create the SmartTouch Platform Engineering user guide?"
  - "How are AI-generated SmartTouch user-guide drafts validated?"
  - "What is the AI-assisted documentation workflow for Platform Engineering?"
owner: tech-writing-guild
reviewer: platform-engineering
review-cadence: quarterly
---

# AI-assisted authoring workflow for the Platform Engineering user guide

This workflow applies controlled AI-assisted authoring to the SmartTouch
Platform Engineering user guide. It covers Observability, Deploy and Release,
and Troubleshooting content. MadCap Flare provides structured authoring and
single sourcing. Git provides change control, and human reviewers remain
accountable for accuracy and publication.

The initial pilot is [Deploy a service](../deploy-release/how-to-deploy-service.md).
After the pilot passes its quality targets, the workflow can expand to the other
Platform Engineering topics.

## Implementation workflow

```mermaid
flowchart TD
    A[1. Select Deploy a service pilot] --> B[2. Create controlled authoring structure]
    B --> C[3. Apply Platform Engineering prompt]
    C --> D[4. Assemble approved source pack]
    D --> E[5. Generate isolated AI draft]
    E --> F[6. Validate against SmartTouch product]
    F --> G{Technical facts confirmed?}
    G -- No --> D
    G -- Yes --> H[7. Run automated and Flare quality checks]
    H --> I{Checks pass?}
    I -- No --> J[Revise in MadCap Flare]
    J --> F
    I -- Yes --> K[8. Move approved content to user guide]
    K --> L[9. Open Git pull request]
    L --> M[10. Apply governance and human approvals]
    M --> N{Technical and editorial approval?}
    N -- No --> J
    N -- Yes --> O[11. Merge, build, publish, and update RAG]
    O --> P[12. Measure quality and improve controls]
    P --> C
```

AI output cannot move directly to publication. Product validation, deterministic
checks, and two human approvals are mandatory gates.

## Current implementation status

| Step | Repository implementation | Status |
| --- | --- | --- |
| 1 | `Deploy a service` selected as the pilot | Configured |
| 2 | Controlled prompt, source, draft, and governance folders | Configured |
| 3 | Platform Engineering prompt with task and troubleshooting patterns | Configured |
| 4 | Platform Engineering source and evidence map | Awaiting approved product evidence |
| 5 | Isolated generator with publication-path protection | Ready after Step 4 |
| 6 | Product-validation criteria for GitOps and `stctl` procedures | Requires a supported SmartTouch environment |
| 7 | Flare checks plus Python, text, API, and MkDocs checks | Configured; MkDocs build verified |
| 8 | Controlled transfer into Flare and the approved portfolio topic | Defined |
| 9 | Pull-request template and Platform Engineering CODEOWNERS routing | Configured |
| 10 | AI policy, confidentiality rules, and human-review checklist | Configured |
| 11 | Build, publication, and approved-content RAG sequence | Defined |
| 12 | Speed, accuracy, reuse, usability, and retrieval measures | Defined |

The repository demonstrates the authoring controls. Step 4 evidence and Step 6
product testing must be completed with the responsible SmartTouch Engineering
or QA team before the pilot can be represented as technically validated.

## 1. Select the Platform Engineering pilot

Use `docs/developers/deploy-release/how-to-deploy-service.md` as the first pilot.
It is suitable because it contains prerequisites, Git and CI actions, deployment
commands, expected results, and verification steps.

Record the baseline:

- time required to produce the first draft;
- time required for Engineering and editorial review;
- number of technical corrections;
- number of style, terminology, and structural findings;
- successful completion rate for a reviewer following the procedure.

Do not expand the workflow until the pilot meets the agreed accuracy target.

## 2. Create the controlled authoring structure

Use these SmartTouch locations:

```text
ai-authoring/
├── prompts/platform-engineering-user-guide.md
├── source-input/platform-engineering-user-guide-source-map.md
├── drafts/
└── governance/

docs/developers/
├── observability/
├── deploy-release/
├── troubleshooting/
└── platform-engineering/
```

Generate drafts only in `ai-authoring/drafts/`. Create the final topic from the
approved Platform Engineering topic template in MadCap Flare. Keep reusable
prerequisites, warnings, and verification steps in snippets; keep product and
version values in variables; use conditions only for verified audience,
environment, or output differences.

## 3. Apply the Platform Engineering prompt

Use `ai-authoring/prompts/platform-engineering-user-guide.md`. The prompt
supports two topic patterns:

- task topics for Observability and Deploy and Release;
- symptom-to-resolution topics for Troubleshooting.

The prompt prohibits invented commands, flags, labels, configuration values,
timing claims, and product behaviour. Missing evidence must appear as a specific
`[SME INPUT REQUIRED]` marker.

Version the prompt in Git and record its path in every generated draft.

## 4. Assemble the approved source pack

Complete
`ai-authoring/source-input/platform-engineering-user-guide-source-map.md` with:

- accepted requirements or specifications;
- current `stctl` command definitions;
- Engineering and QA notes;
- verified GitHub Actions, Harbor, Argo CD, Grafana, Loki, OpenTelemetry, and
  Kubernetes behaviour relevant to the topic;
- supported environments, namespaces, roles, permissions, and versions;
- tested inputs, outputs, error messages, limitations, and recovery steps.

The existing published topic can provide context, but it cannot independently
prove current product behaviour. Do not send credentials, customer data,
production data, private certificates, or unapproved roadmap information to the
model.

## 5. Generate an isolated first draft

Run the Platform Engineering command documented in `ai-authoring/README.md`.
The generator:

- uses the specialised Platform Engineering prompt;
- writes only to `ai-authoring/drafts/`;
- records the source, prompt, model, owners, and MadCap Flare authoring tool;
- labels the result `ai-draft`;
- blocks direct output into the published documentation directory.

Treat the result as source material for a writer, not as a publishable topic.

## 6. Validate the draft against SmartTouch

A technical writer performs the procedure in a supported environment. For the
Deploy a service pilot, validate:

- required access, role, environment, namespace, and starting state;
- the `smarttouch.yaml` change;
- Git commands and pull-request behaviour;
- GitHub Actions results and Harbor image handling;
- Argo CD deployment behaviour;
- every `stctl` command, option, status, and expected result;
- probe results, failure paths, rollback guidance, and timing claims.

Engineering or QA confirms the behaviour. The writer records evidence and
resolves every SME marker. If a statement cannot be confirmed, remove it or
return it to the source-pack stage.

## 7. Run automated and MadCap Flare checks

Use MadCap Flare to check topic structure, styles, snippets, variables,
conditions, TOC placement, broken links, and affected HTML5 or PDF targets.

Run the repository checks:

```powershell
python scripts/validate_ai_user_guide.py ai-authoring/drafts --mode draft
python scripts/validate_procedures.py
npm run lint-docs
npm run lint:openapi
mkdocs build --strict
```

Review terminology, accessibility, localisation readiness, link validity, and
retrieval metadata. Automated checks support human review; they do not establish
technical accuracy.

## 8. Move only approved content into the user guide

After validation, create or update the appropriate MadCap Flare topic and
transfer only confirmed content. Apply the approved topic template, style sheet,
snippets, variables, conditions, metadata, links, and TOC entry.

For the current SmartTouch portfolio build, update the corresponding approved
Markdown topic under `docs/developers/`. Never copy an unresolved AI draft
directly into either authoring system.

Update the review status and validation date only after the evidence is complete.

## 9. Open a Git pull request

Create a feature branch and include:

- the source or work-item reference;
- the prompt and model record;
- the affected Platform Engineering topics and reusable Flare content;
- the test environment and validation evidence;
- resolved SME questions;
- automated-check results;
- screenshots or generated-output evidence when the user interface changes.

The CODEOWNERS rules route Observability, Deploy and Release, Troubleshooting,
and AI-authoring changes to the technical and documentation reviewers.

## 10. Apply governance and human approval

Use `ai-authoring/governance/ai-usage-policy.md` and
`ai-authoring/governance/user-guide-review-checklist.md`.

Publication requires:

1. Platform Engineering or QA approval of technical behaviour.
2. Technical Writing approval of structure, terminology, usability,
   accessibility, and style.
3. Successful automated checks and target builds.
4. Confirmation that prohibited or confidential information was not supplied to
   the model.

AI cannot approve technical accuracy, merge the pull request, or authorise
publication.

## 11. Merge, build, publish, and update retrieval

After approval:

1. Merge the pull request into the publication branch.
2. Build the affected MadCap Flare HTML5 or PDF targets.
3. Build and deploy the current SmartTouch MkDocs portfolio.
4. Perform a post-publication smoke test of navigation, links, commands, and
   search.
5. Ingest only approved, published topics into the existing `ai-docs` pipeline.
6. Run retrieval and grounded-answer evaluations for the new or changed topic.

The RAG system must never index staging drafts from `ai-authoring/drafts/`.

## 12. Measure and improve the workflow

Compare the result with the baseline:

| Measure | Purpose |
| --- | --- |
| Source-to-draft time | Measures authoring acceleration |
| Draft-to-approval time | Identifies review delays |
| Unsupported AI claims | Measures grounding risk |
| Engineering corrections | Measures technical draft quality |
| Reused Flare content | Measures single-sourcing effectiveness |
| Validation and build failures | Identifies preventable quality problems |
| Procedure completion rate | Measures user-guide usability |
| Retrieval-answer accuracy | Measures suitability for AI-assisted help |
| Support cases after publication | Measures user impact |

Use the results to refine the prompt, source map, Flare template, reusable
content, validation rules, and review checklist. Expand next to Observability,
then Troubleshooting, only after the pilot produces reliable results.

## Control summary

| Stage | AI contribution | Required human control |
| --- | --- | --- |
| Source preparation | None | Engineering approves the evidence |
| First draft | Produces structured text | Writer checks grounding and completeness |
| Flare authoring | Suggests reusable candidates | Writer implements structure and reuse |
| Product validation | None | Writer tests; Engineering or QA confirms |
| Quality checks | Helps identify patterns | Writer evaluates and resolves findings |
| Approval | None | Technical and editorial reviewers approve |
| Publication and RAG update | None | Approved pipeline publishes and updates retrieval |
