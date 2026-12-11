# docflow: the SmartTouch documentation workflow agent

docflow runs every documentation item through one path:
**Jira issue → brief → evidence → SME-approved brief → AI draft → reviewed PR → publish → verify**.

It works for any kind of guide, not only API docs. Each brief picks a **profile**
(`api-how-to`, `api-reference`, `user-guide`, `installation`, `deployment`,
`troubleshooting`, `explanation`, `tutorial`). The profile sets the page structure the drafter
writes to and the evals that score it, and it decides which guardrails apply.

Jira holds the state. GitHub Actions does the work. AI helps at two steps (finding evidence
and writing a first draft), and people decide at every gate. docflow never merges a PR, and it
never moves a Jira issue out of a stage that needs a human decision (see `states.yaml`).

| Jira status | What starts it | What runs | Who decides to move on |
|---|---|---|---|
| Intake | Writer creates the issue | Nothing | Writer moves it to **Evidence** |
| Evidence | Jira Automation → `docflow-evidence.yml` | Creates `briefs/<KEY>.yaml`; adds candidate evidence from the OpenAPI contract, repository files (READMEs, Dockerfiles, requirements, config, workflows), SME notes, Jira, URLs, and RAG; screens it with input guardrails; records example drift and existing guardrail problems as conflicts; opens a brief PR; moves Jira to Brief Review | Bot |
| Brief Review | — | `docs-gate` validates the brief | **SME** approves evidence, resolves conflicts, sets `status: ready`, merges; then the writer moves Jira to **Drafting** |
| Drafting | Jira Automation → `docflow-draft.yml` | Refuses unless the brief on `main` is ready; drafts pages to the profile from approved evidence only; runs output guardrails (a violation rejects the draft and is reported to Jira); scores the draft with evals; opens a draft PR; moves Jira to In Review | Bot |
| In Review | — | `docs-gate` (required: checks plus blocking guardrails on added lines) and scored evals posted as an advisory PR comment | **SME and writer** approve (CODEOWNERS); merge. Move Jira to **Approved** (or let Jira's GitHub integration do it) |
| Approved → Published | `Build and Deploy` on `main` | Existing MkDocs deploy | Bot |
| Published → Verified | `docflow-verify.yml` after the deploy | Optional RAG re-index plus the existing retrieval eval; checks the live page; asks the brief's question; checks that SmartTouch cites the expected page; comments on Jira and moves it to Verified | Bot |
| Maintain | Weekly `docflow-maintain.yml` | Stale/unowned pages, contract operations with no task page, example drift, guardrail problems across the site, broken links → rolling GitHub issue and optional Jira issue | Doc owner triages |

## Commands

Run from the repository root after `pip install -r docflow/requirements.txt`.

```bash
python -m docflow brief new DOCS-12 --title "Install the CLI" --profile installation
python -m docflow evidence DOCS-12            # uses RAG_URL if set; --no-rag to skip
python -m docflow brief validate              # all briefs; add --require-ready before drafting
python -m docflow examples                    # API examples in docs/ vs docs/openapi/v2/*.yaml
python -m docflow draft DOCS-12 --dry-run     # print the exact prompt; drop --dry-run to draft
python -m docflow eval --brief DOCS-12        # scored evals; add --judge for the LLM rubric
python -m docflow guard --changed-from origin/main   # guardrails on lines you added
python -m docflow eval-suite                  # golden cases: do the evals and guardrails still work?
python -m docflow calibration                 # reviewer verdicts → promote or tune rules
python -m docflow verify DOCS-12 --site-url https://chrisjohn83.github.io/SmartTouch-Cloud-Platform
python -m docflow maintain                    # freshness, coverage, and guardrail report
python -m pytest -q docflow/tests
```

## Profiles: one workflow for every kind of guide

| Profile | Diátaxis | Required sections (from `profiles.yaml`) | Extra checks |
|---|---|---|---|
| `api-how-to` | how-to | Prerequisites, Verify the result | Examples must match the OpenAPI contract |
| `api-reference` | reference | — | Examples must match the OpenAPI contract |
| `user-guide` | how-to | Prerequisites, Steps, Verify the result | Commands traced to evidence |
| `installation` | how-to | Prerequisites, Install, Verify the installation, Troubleshooting | Pinned versions (G-UNPINNED) |
| `deployment` | how-to | Prerequisites, Steps, Verify the deployment, Roll back (section or link), Troubleshooting | Pinned versions; warnings before destructive steps |
| `troubleshooting` | how-to | Symptom, Cause, Resolution | Commands traced to evidence |
| `explanation` | explanation | — | — |
| `tutorial` | tutorial | What you'll build, Prerequisites, Steps, Next steps | Commands traced to evidence |

A brief's `sources` say where the truth comes from when there is no OpenAPI contract:

```yaml
sources:
  - {kind: file, path: services/platform-api-v2/README.md, locator: Run locally}  # a heading
  - {kind: file, path: services/platform-api-v2/Dockerfile}       # FROM/EXPOSE/CMD/ENV lines
  - {kind: file, path: services/platform-api-v2/requirements.txt} # pinned dependencies
  - {kind: file, path: .github/workflows/deploy.yml, locator: 16-35}  # a line range
  - {kind: note, text: "Supported on Windows 11\nRequires Python 3.12"}  # SME facts, one per line
  - {kind: jira, key: DOCS-9, summary: "Default port changed to 8090 in 2.1"}
  - {kind: url, url: https://..., summary: "The fact taken from that page"}
must_cover:          # acceptance criteria, checked by the E-COVERAGE eval
  - Start the API with uvicorn on port 8090
```

The pilots are `briefs/DOCS-1.yaml` (API how-to), `briefs/DOCS-2.yaml` (installation:
Windows local development), and `briefs/DOCS-3.yaml` (deployment: deploy and roll back a
service).

## Evals

Evals **measure** quality and are **advisory**. They give each linked brief a score per
eval and post the findings as one PR comment that updates in place. They never fail
`docs-gate`. The drafter also adds the scores to the PR body it opens.

| Eval | What it measures | How |
|---|---|---|
| **E-STRUCTURE** | The page has the sections its profile requires | Heading patterns from `profiles.yaml`; overview pages (`index.md`) are exempt |
| **E-PROCEDURE** | Steps are ordered, not too long, and precise | Numbered steps present, at most 12 steps, no vague words (the list from `build/validation/weak_instructions.json`), no TODO markers, sentences of 30 words or fewer |
| **E-CLAIMS** | New specifics are traceable | Every **added** command, inline term, version, and port must appear in approved evidence, the contract, or the previous page version |
| **E-COVERAGE** | The brief's acceptance criteria are met | Each `must_cover` item's key words appear on the pages |
| **E-CONTRACT** | API examples match the spec | Method, path, and body fields against OpenAPI (API profiles) |
| **E-JUDGE** *(optional)* | Rubric: accuracy, completeness, task focus, clarity, safety (1–5) | LLM judge with the versioned prompt `prompts/judge_v1.md`; only sees approved evidence; its input passes the guardrails. Turn on with the repository variable `DOCFLOW_JUDGE=true` |
| RAG retrieval *(after publish)* | The index still retrieves the right pages | Your existing `ai_docs.evaluate_retrieval` runs on the rebuilt index in `docflow-verify.yml` |
| Citation *(after publish)* | SmartTouch answers the brief's question from the new page | `docflow verify` |

**Evaluating the evals.** Two mechanisms keep the evals honest:

1. **Golden suite.** `golden/cases.yaml` holds labelled examples: good and bad
   installation pages, deployments with and without warnings or rollback, invented commands,
   ports, and versions, secrets, injection, and more. `docflow eval-suite` reports
   precision and recall per rule, and CI fails if any case behaves differently from its
   label. Add a case whenever a reviewer reports a false positive or a miss.
2. **Calibration.** Reviewers log each finding as `useful` or `noise` in
   `calibration.csv`. `docflow calibration` reports precision per rule and recommends:
   - **Promote** at 20 or more findings with at least 90% precision. Set the rule to `pr: block`
     in `guardrails.yaml`, or turn the eval into a guardrail.
   - **Tune** below 60% precision. Tighten the rule or lower it to `info`.

## Guardrails

Guardrails are **hard limits** (`guardrails.yaml`, enforced by `guardrails.py`). They
run at three points, and each rule has its own severity at each point:

| Point | When | What happens on `block` |
|---|---|---|
| **Input** | Before anything reaches a model | Secrets and personal emails are redacted. Evidence containing instructions to the model is dropped. Oversized prompts are refused |
| **Draft output** | On the model's reply, before any file is written | The draft is rejected, nothing is written, and the findings go to the job summary and Jira |
| **PR** | `docs-gate` on every PR (human or bot), **only on added or changed lines** | The required check fails; `warn` rules are only reported |

| Rule | Catches | Draft | PR |
|---|---|---|---|
| G-SECRET | Keys, tokens, passwords, private keys, database URLs with passwords (`demo-token` is allowlisted) | block | block |
| G-PII | Personal email addresses | block | warn |
| G-INJECTION | "Ignore previous instructions" and similar text in evidence or pages | block | warn |
| G-DESTRUCTIVE | `rm -rf`, `kubectl delete`, `helm uninstall`, `DROP TABLE`, force-push, `terraform destroy`, and similar commands without a warning admonition in the 8 lines before them | block | block |
| G-INSECURE | `curl … \| bash`, `-k/--insecure`, `-SkipCertificateCheck`, `chmod 777`, disabled TLS, unrestricted execution policy | block | block |
| G-UNPINNED | `:latest`, unversioned `pip`/`npm` installs, `/releases/latest/` (installation and deployment profiles) | block | warn |
| G-LOCAL-PATH | Personal paths such as `C:\Users\chris\…` | block | warn |
| G-URL | Links to domains that are neither allowlisted nor in the evidence | block | warn |
| G-UNSUPPORTED-COMMAND | New commands that are neither in the evidence nor on the previous page | block | warn |
| G-SCOPE | The model wrote a page that is not in the brief | block | — |
| G-FRONT-MATTER | `owner`, `reviewer`, or `ai-retrieval-questions` was removed | block | warn |
| G-PAGE-GROWTH | A draft grew a page more than 3x | block | — |

**Process guardrails** are enforced in code and workflow permissions rather than patterns:

- docflow never merges, and it never leaves a human-gate stage (`states.yaml`).
- Drafting refuses a brief that isn't `ready` or has open conflicts.
- Only SME-approved evidence reaches the model, and output that cites anything else is rejected.
- Each job's token is scoped to this repo, and draft branches are never overwritten.
- `DOCFLOW_ENABLED=false` pauses every trigger.

**Existing problems** don't block unrelated PRs. When a brief is created, `docflow evidence`
records guardrail problems already on its pages as conflicts, so the SME decides whether
the draft must fix them. `docflow maintain` reports them weekly across the whole site.
Today it reports four personal `C:\Users\chris\…` paths, and the installation guides that
pipe `curl` into `bash` will be reported once they are published.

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
| `DOCFLOW_JUDGE` | `true` to add the LLM rubric eval on PRs | evals (optional) |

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
- **Guardrails block; evals advise.** Deterministic checks and blocking guardrails gate
  merges. Evals score and comment. An eval becomes a guardrail only after calibration shows
  that it is accurate.
- **Traceable.** Each draft appends model, prompt version, date, and the evidence IDs used
  to the brief's `provenance`.
- **Safe to re-run.** Evidence updates the same branch and PR. Drafting refuses to
  overwrite an existing draft branch.

## Extending it

- New profile: add it to `profiles.yaml` with its sections and guidance, then add golden
  cases for it.
- New guardrail: add a rule to `guardrails.yaml`, then add at least one `expect` case and one
  `expect_absent` case to `golden/cases.yaml`.
- New prompt: add `prompts/draft_v3.md`, bump `PROMPT_VERSION` in `draft.py`, and compare
  eval scores for drafts from both versions on the same briefs before switching.
- Other products: copy `docs-gate.yml`'s jobs into a reusable workflow
  (`on: workflow_call`) in a shared repo once the pilot is stable.
- Releases: `deploy.yml` publishes every push to `main`. To publish at a target release
  instead, switch to versioned docs (for example, `mike`) and run docflow-verify after the
  release deploy.
