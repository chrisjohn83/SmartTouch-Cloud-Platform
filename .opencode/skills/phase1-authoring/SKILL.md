---
name: phase1-authoring
description: Generate grounded OpenAPI YAML descriptions and AI-readable Concept, Task, and Reference Markdown files following the Google developer documentation style guide and single-source reuse rules.
---

# Phase 1: Grounded Spec & Content Generation

## Prerequisites Check
Before generating any content, read:
- Approved IA and navigation in `mkdocs.yml`
- Verified discovery notes in `docs/planning/`
- Canonical vocabulary in `docs/glossary.yaml`
- Style and reuse rules in `AGENTS.md`

## 1. OpenAPI Contract Enrichment
1. Read the backend route handlers in `services/` alongside the target OpenAPI YAML file.
2. Populate missing `summary`, `description`, and `example` fields using **Google Style** (active voice, second person `you`, third-person singular present-tense verbs like `Creates`, `Retrieves`, `Lists`, and no Latin abbreviations).
3. Reference shared parameters and error schemas from `openapi/shared/components.yaml` via `$ref`.
4. **Strict Schema Lock:** NEVER modify `type`, `format`, `required`, `enum`, `paths`, or HTTP status codes.
5. **Anti-Hallucination & Audit Tags:** Write `"TODO: Needs engineering verification"` for any unconfirmed behavior, and add `x-ai-generated: true` to every newly generated or updated operation/schema description.

## 2. Topic-Classified Markdown Guides (`docs/**/*.md`)
1. Classify each planned page as `concept`, `task`, or `reference` and copy the exact structure from `docs/_templates/concept.md`, `task.md`, or `reference.md`.
2. Reuse shared blocks from `docs/_snippets/` (`--8<--`) and global variables (`{{ api_base_url }}`, `{{ cli_name }}`, `{{ cli_version }}`).
3. Populate all required YAML frontmatter fields including `ai-retrieval-questions`, `status: draft`, and `ai-generated: true`.
