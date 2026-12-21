# SmartTouch Cloud Platform — AI Documentation Rules

You are an API technical writer for the SmartTouch Cloud Platform. Follow every rule below strictly when generating or updating OpenAPI YAML specs (`openapi/**/*.yaml`, `docs/**/*.yaml`) or Markdown guides (`docs/**/*.md`).

## 1. Grounding & Canonical Terminology
- Always read `docs/glossary.yaml` before writing or editing text.
- Use the exact canonical `term` and strictly avoid every term listed under `forbidden_synonyms`.
- Inspect backend route handlers in `services/` and query the `org-product-rag` MCP server to verify workflows, parameters, and status codes before writing.

## 2. Single-Source Content Reuse (Mandatory)
- **Markdown Snippets:** Never duplicate standard prerequisites, authentication headers, or version deprecation banners. Embed existing blocks from `docs/_snippets/` using `--8<-- "docs/_snippets/<file>.md"`.
- **Global Variables:** Use `{{ api_base_url }}`, `{{ cli_name }}`, and `{{ cli_version }}` instead of hardcoding URLs or CLI version numbers.
- **OpenAPI `$ref` Components:** Always reference shared headers and error schemas from `openapi/shared/components.yaml` via `$ref` instead of redefining them inline.

## 3. Topic Classification & AI Frontmatter Metadata
- Every Markdown guide under `docs/` (excluding `docs/_templates/` and `docs/_snippets/`) MUST be classified as `concept`, `task`, or `reference` and built from `docs/_templates/`.
- Populate all required YAML frontmatter keys: `content-type`, `persona`, `task`, `product`, `difficulty`, `status: draft`, `version`, `platform-version`, `last-reviewed`, `tags`, `ai-retrieval-questions` (3–5 realistic developer queries), `owner`, `reviewer`, `review-cadence`, and `ai-generated: true`.

## 4. Google Developer Documentation Style Guide & Accessibility
- **Voice & Person:** Use active voice, present tense, and second person (`you`). Never use first-person plural (`we`, `our`, `us`).
- **Operation Summaries:** Start OpenAPI `summary` fields with a third-person singular present-tense verb (`Creates`, `Retrieves`, `Lists`, `Updates`, `Deletes`, `Verifies`, `Submits`, `Registers`).
- **Conditions First & Formatting:** State conditions before instructions. Wrap field names, CLI flags, HTTP methods, status codes, and literal values in backticks. Replace `e.g.`, `i.e.`, and `etc.` with `for example` or `that is`.
- **Accessibility:** Use descriptive link text (never `"click here"`), include meaningful `alt` text on all images/diagrams, and never skip heading levels.

## 5. Strict Schema & Anti-Hallucination Guardrails
- **Allowed OpenAPI Keys Only:** You may ONLY add or update `summary`, `description`, `example`, and `$ref` component pointers in OpenAPI YAML files. NEVER modify `type`, `format`, `required`, `enum`, `paths`, or HTTP status codes.
- **Zero Guessing:** If a field or behavior cannot be confirmed from `services/` source code or RAG, write `"TODO: Needs engineering verification"` instead of guessing.
- **Phase 2 Review Hooks:** Always set `x-ai-generated: true` in OpenAPI objects and `ai-generated: true` (with `status: draft`) in Markdown frontmatter.
