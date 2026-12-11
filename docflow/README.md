# docflow: the SmartTouch documentation workflow agent

docflow runs every documentation item through one path:
**Jira issue → brief → evidence → SME-approved brief → AI draft → reviewed PR → publish → verify**.

Jira holds the state. GitHub Actions does the work. AI helps at two steps (finding evidence
and writing a first draft), and people decide at every gate. docflow never merges a PR, and it
never moves a Jira issue out of a stage that needs a human decision (see `states.yaml`).

| Jira status | What starts it | What runs | Who decides to move on |
|---|---|---|---|
| Intake | Writer creates the issue | Nothing | Writer moves it to **Evidence** |
| Evidence | Jira Automation → `docflow-evidence.yml` | Creates `briefs/<KEY>.yaml`, adds contract and RAG evidence, flags example drift as conflicts, opens a brief PR, moves Jira to Brief Review | Bot |
| Brief Review | — | `docs-gate` validates the brief | **SME** approves evidence, resolves conflicts, sets `status: ready`, merges; then the writer moves Jira to **Drafting** |
| Drafting | Jira Automation → `docflow-draft.yml` | Refuses unless the brief on `main` is ready; drafts pages from approved evidence only; opens a draft PR; moves Jira to In Review | Bot |
| In Review | — | `docs-gate` (required) plus advisory draft evals posted as a PR comment | **SME and writer** approve (CODEOWNERS); merge. Move Jira to **Approved** (or let Jira's GitHub integration do it) |
| Approved → Published | `Build and Deploy` on `main` | Existing MkDocs deploy | Bot |
| Published → Verified | `docflow-verify.yml` after the deploy | Optional RAG re-index; checks the live page; asks the brief's question; checks that SmartTouch cites the expected page; comments on Jira and moves it to Verified | Bot |
| Maintain | Weekly `docflow-maintain.yml` | Stale/unowned pages, contract operations with no task page, example drift, broken links → rolling GitHub issue and optional Jira issue | Doc owner triages |

## Commands

Run from the repository root after `pip install -r docflow/requirements.txt`.

```bash
python -m docflow brief new DOCS-12 --title "Device API V2: register a device"
python -m docflow evidence DOCS-12            # uses RAG_URL if set; --no-rag to skip
python -m docflow brief validate              # all briefs; add --require-ready before drafting
python -m docflow examples                    # API examples in docs/ vs docs/openapi/v2/*.yaml
python -m docflow draft DOCS-12 --dry-run     # print the exact prompt; drop --dry-run to draft
python -m docflow eval --brief DOCS-12        # advisory review findings
python -m docflow verify DOCS-12 --site-url https://chrisjohn83.github.io/SmartTouch-Cloud-Platform
python -m docflow maintain                    # freshness and coverage report
python -m pytest -q docflow/tests
```

## One-time setup

### 1. GitHub repository settings

**Variables** (Settings → Secrets and variables → Actions → Variables):

| Name | Example | Used by |
|---|---|---|
| `JIRA_BASE_URL` | `https://yourco.atlassian.net` | all Jira updates |
| `JIRA_PROJECT` | `DOCS` | maintenance issues (optional) |
| `RAG_URL` | `https://<your-render-service>.onrender.com` | evidence and verify |
| `DOCS_SITE_URL` | defaults to the GitHub Pages URL | verify |
| `DOCFLOW_MODEL` | defaults to `claude-sonnet-5-5` | draft |
| `DOCFLOW_APP_ID` | GitHub App ID | opening PRs that trigger checks (recommended) |
| `RAG_SYNC_ENABLED` | `true` | re-index after publish |
| `DOCFLOW_ENABLED` | set to `false` to pause every docflow trigger | kill switch |

**Secrets:** `JIRA_EMAIL` and `JIRA_API_TOKEN` (these already exist for release notes),
`ANTHROPIC_API_KEY` (already exists), `DOCFLOW_APP_PRIVATE_KEY`, and for re-indexing
`OPENAI_API_KEY` and `RAG_DATABASE_URL`. Create a `rag-production` environment; add required
reviewers to it if index updates need sign-off.

**GitHub App:** PRs opened with the default `GITHUB_TOKEN` do not trigger other workflows, so
`docs-gate` would not run on bot PRs. Create a GitHub App with *Contents: read & write* and
*Pull requests: read & write*, install it on this repo only, and set `DOCFLOW_APP_ID` and
`DOCFLOW_APP_PRIVATE_KEY`. Without it, docflow falls back to `GITHUB_TOKEN`, and someone has
to push to the PR, or close and reopen it, before checks run.

**Branch ruleset for `main`:** require a pull request, require review from Code Owners, and
require the single status check **`docs-gate`**. Replace the placeholder owners in
`.github/CODEOWNERS` with real users or teams first.

### 2. Jira

Add these statuses to the documentation workflow, in this order (or rename them in
`states.yaml` → `jira_status`): Intake, Evidence, Brief Review, Drafting, In Review, Approved,
Published, Verified, Done.

Create two **Jira Automation** rules. Each one uses the *Send web request* action:

- **When** the issue transitions to *Evidence* → POST to
  `https://api.github.com/repos/chrisjohn83/SmartTouch-Cloud-Platform/dispatches`
- **When** the issue transitions to *Drafting* → POST to the same URL

Headers: `Accept: application/vnd.github+json` and `Authorization: Bearer <token>`. Mark the
Authorization header as hidden. Use a fine-grained token limited to this repository with
*Contents: read & write*, which is required for `repository_dispatch`. Bodies:

```json
{"event_type": "docflow-evidence", "client_payload": {"issue": "{{issue.key}}", "title": "{{issue.summary.jsonEncode}}"}}
```

```json
{"event_type": "docflow-draft", "client_payload": {"issue": "{{issue.key}}"}}
```

Until the rules exist, start the same steps by hand from the **Actions** tab with
*Run workflow* on `Docflow evidence` or `Docflow draft`.

## Design rules

- **Evidence is approved, not assumed.** Everything gathered automatically is a
  `candidate`. Only `approved` evidence reaches the drafting prompt, and the drafter's
  output is rejected if it cites anything else.
- **The contract wins.** OpenAPI operations become evidence first. Examples that disagree
  with the contract become open conflicts, and a brief with open conflicts cannot be `ready`.
- **Deterministic checks gate; AI checks advise.** `docs-gate` blocks merges. Draft evals
  are posted as one updated PR comment. Promote an eval to blocking only after it has
  proven accurate on real drafts.
- **Traceable.** Each draft appends model, prompt version, date, and the evidence IDs used
  to the brief's `provenance`.
- **Safe to re-run.** Evidence updates the same branch and PR. Drafting refuses to
  overwrite an existing draft branch.

## Extending it

- New prompt: add `prompts/draft_v2.md`, bump `PROMPT_VERSION` in `draft.py`, and compare
  drafts from both versions on the same brief before switching.
- Other products: copy `docs-gate.yml`'s jobs into a reusable workflow
  (`on: workflow_call`) in a shared repo once the pilot is stable.
- Releases: `deploy.yml` publishes every push to `main`. To publish at a target release
  instead, switch to versioned docs (for example, `mike`) and run docflow-verify after the
  release deploy.
