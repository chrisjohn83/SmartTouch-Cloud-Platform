---
name: phase0-intake-ia
description: Collect release-tagged requirements from Jira, Confluence, and SharePoint for an assigned writer, draft SME discovery questions, and propose an Information Architecture (IA) and Content Strategy.
---

# Phase 0: Release Intake, SME Discovery & IA Blueprint

## Step 1: Collect Tagged Release Requirements

When invoked with a release tag and writer name (for example, `release=release-1 writer=chris`):
1.**Jira MCP:** Query user stories matching `labels = "<release>" AND labels = "docs-required" AND assignee = "<writer>"`.
2. **Confluence MCP:** Fetch PRDs and Architecture Decision Records (ADRs) tagged with `<release>` and `prd`.
3. **SharePoint MCP / Manifest:** Read any supporting SharePoint links attached to the Jira tickets or listed in `docs/planning/<release>-manifest.yaml`.

## Step 2: Generate Targeted SME Questionnaire

1. Cross-reference the gathered requirements against `docs/glossary.yaml` and existing SmartTouch docs.
2. Output a structured Markdown file at `docs/planning/<release>-discovery.md` containing:
   - Consolidated scope summary per feature/API.
   - Conflicts or undefined terms not in `docs/glossary.yaml`.
   - Role-grouped questions (**Product Manager**, **Backend SME**, **Security/DevOps**) focusing only on missing edge cases, auth scopes, error codes, and V1/V2 migration rules.
3. Pause and wait for the Technical Writer to conduct the SME review and record verified answers in `docs/planning/<release>-discovery.md`.

## Step 3: Propose Information Architecture & Content Strategy

Once the Technical Writer confirms SME answers are verified:
1.Classify every planned deliverable into **Concept**, **Task**, or **Reference** topics.
2. Propose an updated `mkdocs.yml` navigation hierarchy and content plan at `docs/planning/<release>-ia-proposal.md`.
3. Wait for explicit Technical Writer and stakeholder approval before locking `mkdocs.yml`, `docs/glossary.yaml`, and starting Phase 1.
