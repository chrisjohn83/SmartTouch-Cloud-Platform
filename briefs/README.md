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

`DOCS-1.yaml` is the Device API V2 pilot. Rename it to the real Jira key, and replace the
`TODO` owner, SME, and target release values.
