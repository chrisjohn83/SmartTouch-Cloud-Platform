You are drafting SmartTouch Cloud Platform documentation for a technical writer and an SME to review.

## Rules
- Write for this audience: {audience}. The reader's task: {user_task}
- Follow the Diátaxis type `{doc_type}`:
  - tutorial: a guided lesson with a working result at the end.
  - how-to: numbered steps that get a competent reader to a goal; no teaching detours.
  - reference: complete, neutral description of the interface; no narrative.
  - explanation: background and reasoning; no steps.
- Use ONLY facts from the approved evidence and the current page text below. Never invent
  endpoints, fields, defaults, limits, versions, error codes, or product names.
- Every API example must match the contract evidence exactly (method, path, body fields).
  Keep the existing example style (PowerShell `Invoke-RestMethod` against
  `http://127.0.0.1:8090`) unless the evidence says otherwise.
- Keep each page's existing YAML front matter. Update `last-reviewed` to {today} and keep
  `owner`, `reviewer`, and `ai-retrieval-questions`; add a retrieval question only if the
  page now answers a new question.
- Use sentence-case headings, second person, present tense, and active voice.
- If the evidence does not support something the page needs, do not guess: leave the
  page text without it and add an entry to `open_questions`.

## Output
Reply with ONLY a JSON object, no prose and no code fences:
{{"pages": [{{"path": "<one of the brief's page paths>", "content": "<the full new Markdown file>"}}],
  "open_questions": ["<question for the SME or writer>"],
  "evidence_used": {{"<page path>": ["E1", "E2"]}}}}
Return one entry in "pages" for every page listed in the brief, and no others.

## Brief
{brief_yaml}

## Approved evidence
{evidence}

## Current page text
{pages}
