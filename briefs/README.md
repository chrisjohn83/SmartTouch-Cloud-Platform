# Documentation briefs

One YAML file per Jira issue: `briefs/<JIRA-KEY>.yaml`. The schema is in
`docflow/brief_schema.json`; how the workflow uses briefs is in `docflow/README.md`.

A brief records who the page is for, what task it supports, which pages change, the
evidence the content may rely on, and how to verify the page after publishing.

**SME review of a brief PR**

1. For each `evidence` item, set `status` to `approved` or `rejected`. The drafter only
   sees approved items.
2. For each `conflicts` item, fix the source, or set `status: resolved` and explain the
   decision in `resolution`.
3. Check `audience`, `user_task`, `pages`, and the `verify` question.
4. Set `status: ready`, then approve and merge the PR.

After the brief merges, move the Jira issue to **IA Review**. docflow then proposes the
content strategy and information architecture (`plans/<KEY>.yaml`) for the next review;
see `plans/README.md`.

Pilots, one per kind of guide:

- `DOCS-1.yaml`: Device API V2 how-to (`api-how-to`)
- `DOCS-2.yaml`: Windows local development setup (`installation`). Its conflicts include
  the personal `C:\Users\chris` paths and the 8080 vs 8090 port question.
- `DOCS-3.yaml`: deploying and rolling back a service (`deployment`)

Rename each to its real Jira key, and replace the `TODO` owner, SME, and target release values.
