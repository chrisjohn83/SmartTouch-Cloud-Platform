# docflow: the SmartTouch documentation workflow agent

docflow runs every documentation item through one path:
**Jira issue → brief → evidence → SME-approved brief → content strategy and IA plan →
human IA review → AI draft → reviewed PR → publish → verify**.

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
| Brief Review | — | `docs-gate` validates the brief | **SME** approves evidence, resolves conflicts, sets `status: ready`, merges; then the writer moves Jira to **IA Review** |
| IA Review | Jira Automation → `docflow-plan.yml` | Proposes `plans/<KEY>.yaml` (content strategy, page set, outlines, nav, metadata, links) from the output-type template and the live site; opens a plan PR whose description is the review view; `docs-gate` refreshes that view on every push | **Content lead, writer, and SME** correct the structure, tick the checklist, set `review.decision: approved`, merge; then move Jira to **Drafting** |
| Drafting | Jira Automation → `docflow-draft.yml` | Refuses unless the brief is ready **and the plan is approved**; syncs the brief to the plan and scaffolds new pages (`docflow plan start`); drafts pages to the profile from approved evidence only; runs output guardrails (a violation rejects the draft and is reported to Jira); scores the draft with evals; opens a draft PR; moves Jira to In Review | Bot |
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
python -m docflow plan new DOCS-12           # propose the content strategy and IA
python -m docflow plan review DOCS-12        # the human review view (Markdown)
python -m docflow plan validate DOCS-12      # checks; add --require-approved before drafting
python -m docflow plan map DOCS-12           # write maps/DOCS-12.ditamap from the plan
python -m docflow plan start DOCS-12         # after approval: sync brief, scaffold pages, DITA map, nav entries
python -m docflow dita --changed-from origin/main   # DITA-aligned Markdown scores for changed pages
python -m docflow reuse check                # keys, snippets, conditions (blocking in docs-gate)
python -m docflow export --channel pdf --build      # one source, many channels (see below)
python -m docflow draft DOCS-12 --dry-run     # print the exact prompt; drop --dry-run to draft
python -m docflow eval --brief DOCS-12        # scored evals; add --judge for the LLM rubric
python -m docflow guard --changed-from origin/main   # guardrails on lines you added
python -m docflow eval-suite                  # golden cases: do the evals and guardrails still work?
python -m docflow calibration                 # reviewer verdicts → promote or tune rules
python -m docflow verify DOCS-12 --site-url https://chrisjohn83.github.io/SmartTouch-Cloud-Platform
python -m docflow maintain                    # freshness, coverage, and guardrail report
python -m docflow ui                          # the docflow interface: every phase in the browser
python -m docflow impact --base origin/main    # pages to review for what this branch changed
python -m docflow exec --track api --start-services   # run the documented API examples
python -m docflow api check --base origin/main        # the API docs framework's checks (see below)
python -m pytest -q docflow/tests
```

## The docflow interface

The interface lets product managers, writers, and SMEs work through every phase in a browser
instead of editing YAML by hand. It runs on your machine against your clone of the repository.
Everything it changes is an ordinary file (`requests/`, `briefs/`, `plans/`, `maps/`, `docs/`),
so you review, commit, and open a PR the usual way. The sidebar lists the files waiting to be committed.

```bash
pip install -r docflow/requirements.txt
python -m docflow ui                 # opens on http://127.0.0.1:8100
```

Choose your role in the top bar (PM, Writer, or SME) and type your name. The role decides which
actions are enabled, and your name is written into the activity log and the review signatures.
The role is a working convention, not a sign-in: the interface binds to `127.0.0.1` only.

| Phase | Who | What happens |
|---|---|---|
| 1. Intake | PM, writer | Describe the requirement: output type, product area, audience, problem, outcome, reader tasks, acceptance criteria, release, SME, sources, and the API contract. Saved as `requests/REQ-n.yaml`. |
| 2. Jira stories | PM, writer | docflow turns the requirement into one epic and one story per recommended page, using the output type's page set. It matches reader tasks and acceptance criteria to stories. Edit the stories, then export them as **CSV** (Jira's external system import) or **JSON**. Nothing is sent to Jira. |
| 3. RAG coverage | PM, writer | Each story is compared with what is already published. docflow uses SmartTouch RAG when `RAG_URL` is set. Otherwise it uses a local search over the published pages. Each story is marked covered, partial, or a gap, with a suggestion to update a page or create a new one. |
| 4. Brief and fact check | Writer, SME | The writer creates a brief for a story (keyed by its Jira key, or `DRAFT-n` until there is one), and docflow gathers evidence. The fact check shows which must-cover items are supported by approved evidence. The SME approves or rejects each piece of evidence, resolves conflicts, and approves the brief. |
| 5. IA and content strategy | Writer, SME, content lead | docflow proposes the strategy, page set, outlines with DITA types, navigation, and metadata. The plan is approved only after the content lead, writer, and SME have all signed and the checklist is complete. |
| 6. Draft | Writer | Starts drafting (brief sync, new page scaffolds, the DITA map, nav entries). Then shows the exact AI prompt, or writes an AI draft when `ANTHROPIC_API_KEY` is set. |
| 7. Review | Writer, SME | Evals, DITA and reuse scores, and guardrails on the lines changed since `HEAD`, with the blocking findings first. |
| 8. Channels | Writer | Builds the web, RAG, PDF, and HTML5 outputs (PDF and HTML5 need `DITA_HOME`). |
| 9. Verify | Writer | After the deploy, checks the live page and asks SmartTouch the brief's question. |

The left pane lists all nine phases for the open request: done phases show a check, the phase the request has reached is marked **Now**, and you can open any phase at any time. Locked actions say which role can use them. Set
`DOCFLOW_ROOT` to serve a different checkout.

**Governance.** The **Governance** tab in the left pane shows the framework's governance model. Each phase also has a
"Governance in this phase" box that names the gate, guardrails, and evals that apply there. The model has six components and covers both tracks, all read
from the live configuration, so the page shows what actually runs:

| Layer | What it is | Source |
|---|---|---|
| Human gates | G1 requirement accepted (PM or writer), G2 brief approved (SME), G3 structure approved (content lead, writer, and SME), G4 content approved (writer and SME) | `states.yaml`, plan sign-offs, CODEOWNERS |
| Guardrails | Hard limits that block: content rules with a severity at the input, draft, and pull-request stages, and process guardrails enforced in code and workflows | `guardrails.yaml`, `governance.py` |
| Evals | Advisory quality scores on every PR, plus retrieval and citation checks after publishing | `evals.py` |
| Style guides | Microsoft Writing Style Guide for user, installation, configuration, deployment, and other guides; Google developer documentation style guide for API docs. Every rule links to its guide page | `styleguides.yaml`, `style.py`, `.vale.ini` |
| CI checks | Every validation step in `.github/workflows`, with its category and effect: required (fails docs-gate), fails its workflow, stops the docflow automation, advisory, or scheduled report | `.github/workflows/*.yml` |
| Assurance | The golden suite (run it from the page) and reviewer calibration, which decide when an eval may become a blocking guardrail | `golden/cases.yaml`, `calibration.csv` |

With a request open, the Human gates view shows whether the request has passed each gate, who passed it, and when, including
evidence counts, open conflicts, the three plan signatures, and the review checklist. The Roles view shows what each role can do.

## Two tracks: General docs and API docs

docflow is one framework with two tracks (`tracks.yaml`). They share the core: requests,
Jira stories, RAG coverage, briefs and the fact check, content strategy and IA, the human
gates, guardrails, DITA and reuse, channels, verify, and the interface. Each track brings
its own output types, style guide, evals, impact detection, and way of running examples.

| | General docs | API docs |
|---|---|---|
| Output types | user-guide, installation, configuration, deployment, troubleshooting, tutorial, explanation | api-how-to, api-reference |
| Style guide | Microsoft Writing Style Guide | Google developer documentation style guide |
| Docs impact (E-IMPACT) | Changed code, script, and config paths → pages, through `impact_map.yaml` and front matter `describes:` | Changed OpenAPI operations → every page that calls or names them |
| Examples (E-EXEC) | Blocks marked `<!-- exec -->` run on a fresh Windows runner | Every call to the local V2 API runs against a fresh reference service |
| Extra checks | | E-CONTRACT, OpenAPI lint, breaking changes, conformance, and the API docs framework: E-REFERENCE, E-GROUND, E-EXAMPLES, E-VERSION, E-REVIEW, E-GUIDES, in its own interface at `/api-docs` |

A request picks its track at intake, and the track limits its output types. A page outside
a brief gets its track from `paths` in `tracks.yaml` (front matter `track:` overrides it),
and its style guide follows the track. The Governance page can show either track or both.

## The API docs framework

The API track has its own workflow, interface, and governance on the same engine
(`apidocs.yaml`, `apidocs/`). Open it with `python -m docflow ui` at
`http://127.0.0.1:8100/api-docs`, or with the **API docs** switch in the top bar.

It covers four kinds of API documentation: the reference and playground; onboarding and
quickstarts; authentication and authorization; and usage guides, versioning, and the
changelog.

### Who owns what

| Layer | Owner | Where |
|---|---|---|
| Structure: paths, parameters, fields, limits, success codes | Engineers (the code) | `services/platform-api-v2/app` (FastAPI) |
| Words: descriptions, errors, deprecations | Writers | `docs/openapi/v2/overlays/<api>.yaml`, `_shared.yaml` |
| Test data: one example step per request, with the recorded response | Writers | `docs/openapi/v2/examples/<api>.yaml` |
| The version | API owner | `services/platform-api-v2/app/version.py` |
| Approved breaking corrections | API owner | `docs/openapi/v2/approvals.yaml` |
| Per-operation reviews | Writer and SME | `docs/openapi/v2/reviews.yaml` (written by the interface) |

`services/platform-api-v2/scripts/export_openapi.py` merges the docs layer into the
generated contract, so the committed documents are always code + docs layer, and the
drift check (`--check`, or `git diff --exit-code`) still holds. The docs layer can't add a
path, a field, or a success code: when the code changes, the export fails until the docs
layer follows.

### Phases

| Phase | What happens | Eval or gate |
|---|---|---|
| Contract | Operations per API, and the errors the code can return (read from the routers with `ast`) against what the contract declares | E-REFERENCE |
| Reference | Descriptions for every operation, parameter, body, and field; errors as Problem Details | E-REFERENCE |
| Grounding | Every sentence traced to the code, the contract, the recorded examples, cited sources, or the docs (RAG, or a local index); invented specifics fail; the rest goes to the SME | E-GROUND |
| Google style | The Google style rules on the descriptions inside the contract | E-STYLE |
| Playground data | Test data from the sandbox seed; the exporter makes it the reference's examples and the playground's prefilled values, with `demo-token` filled in | E-EXAMPLES |
| Guides | Onboarding, auth, and usage pages; which operations each uses; one click starts a docflow request (API track) for a missing usage guide | E-GUIDES, E-EXEC |
| Versioning | oasdiff against the merge base; the bump the changes need; approvals; deprecations; the changelog | E-VERSION, G-API1 |
| Review | A checklist per operation for the writer and the SME; stale when the operation changes | E-REVIEW, G-API2 |
| Publish | The export, the playground copy, the Scalar reference and playground, the pages in the navigation | G4 |

### Commands

```bash
python -m docflow api check --base origin/main     # everything offline + E-VERSION; fails on errors
python -m docflow api coverage                     # E-REFERENCE
python -m docflow api ground                       # E-GROUND and Google style
python -m docflow api examples --start-services    # E-EXAMPLES on a fresh sandbox; --record writes the responses
python -m docflow api version --base origin/main   # E-VERSION (oasdiff if it's on PATH)
python -m docflow api changelog --write            # draft the new version's changelog section
python -m docflow api guides                       # E-GUIDES
python -m docflow api reviews                      # G-API2 state
```

CI: `.github/workflows/api-docs.yml` runs `api check` (with oasdiff) and the live examples
on every pull request that touches the API, its docs layer, or its pages.

### Versioning policy

Patch for documentation only; minor for additions, deprecations, and approved corrections;
breaking changes ship as a new major API. A correction is a breaking change in the contract
that makes it describe what the service already did. The API owner approves it in
`approvals.yaml` (the interface's Versioning phase does this for the SME role), with the
reason. Deprecations need `since`, `sunset` (at least 90 days later), and a `replacement`.
The published policy is `docs/api-reference/versioning.md`.

## Docs impact (E-IMPACT)

When a pull request changes something a page describes, `docflow impact` lists the page.
It runs in docs-gate as an advisory job: it annotates the Files tab and writes the job
summary, but doesn't block yet.

- **API track:** OpenAPI operations are compared between the PR's merge base and its head,
  after resolving `$ref`s and merging path-level parameters into each operation. A shared
  parameter or a referenced schema that changes flags every operation that uses it. Each
  changed operation is matched to the pages that call it (PowerShell or curl examples) or
  name it (method and path, or operationId).
- **General track:** changed files are matched to pages through `docflow/impact_map.yaml`,
  and through any page's front matter `describes: ["path/glob"]`.

The comparison starts at the merge base, so changes made on `main` after the branch was
created are not reported as this PR's. A flagged page is **updated** when the PR changes it,
**acknowledged** when the PR description has a line for it, and **needs review** otherwise:

```text
docs-impact: docs/developers/windows-onboarding/first-api-call.md unaffected, only a log message changed
```

## Executable examples (E-EXEC)

`docflow exec` runs documented code blocks and checks what the page promises
(`exec.yaml`). The `docflow examples` workflow runs it on the pages a PR changed or impacted.
A broken example fails that workflow, which is not yet one of docs-gate's required jobs.

- **API track:** every PowerShell or shell block that calls the local V2 API runs, plus the
  blocks that only set or show variables for it. Blocks run in one session per page, so `$headers`
  set in one block is there for the next. Numbered pages in one folder (`01-prepare.md`,
  `02-submit.md`, ...) are a sequence that shares one session, the way a reader keeps one terminal
  open: page 02 can post the `$body` page 01 built. When a PR changes page 02, pages 01 and 03 run
  with it. Front matter `exec-session: <name>` groups other pages the same way. Pages run in navigation order against one fresh instance of the
  reference service, so a quickstart that registers a device comes before the one that reads it.
  An HTTP error fails the block.
- **General track:** only blocks a writer marks run, on a fresh Windows runner.

Marks are HTML comments on the line before a block, so readers never see them:

```markdown
<!-- exec: expect="sensor-001" expect="online" -->
<!-- exec -->              run this block (General track)
<!-- exec: skip -->        never run this block
<!-- exec: expect-fail --> this block must fail
<!-- exec: timeout=120 -->
```

Placeholders such as `API_TOKEN` and `DEVICE_ID` are replaced from `vars` in `exec.yaml`
(never `$env:API_TOKEN` or `export API_TOKEN=`), and reuse keys are resolved first. On a
Windows machine without PowerShell 7, Windows PowerShell 5.1 is used. The Review phase in
the interface shows the docs impact for your working copy and has a **Run examples** button.

## Style guides

Each kind of documentation follows a published style guide (`styleguides.yaml`):

| Guide | Profiles | Folders (pages outside a brief) |
|---|---|---|
| [Microsoft Writing Style Guide](https://learn.microsoft.com/en-us/style-guide/welcome/) | user-guide, installation, configuration, deployment, troubleshooting, tutorial, explanation | everything else |
| [Google developer documentation style guide](https://developers.google.com/style) | api-how-to, api-reference | `docs/api-reference/`, `docs/playground/`, `docs/openapi/` |

Front matter `style-guide: microsoft` or `style-guide: google` overrides the default for one page.
The guide is applied in three places:

- **Drafting:** prompt `draft_v6` tells the drafter which guide to follow and lists its rules.
- **E-STYLE eval:** scores added or changed lines on every PR. Each finding names the guide's
  rule (`MS-WILL`, `GG-PLACEHOLDERS`), the preferred wording, and a link to the guide page.
  Like every eval it advises; calibrate a rule in `calibration.csv` before promoting it.
- **Vale in CI:** `.vale.ini` runs the official `Microsoft` package on guides and the `Google`
  package on API folders (both vendored in `.github/styles`).

```bash
python -m docflow style                       # whole-site report, worst pages first
python -m docflow style docs/developers/onboarding/index.md --suggestions
```

## Profiles: one workflow for every kind of guide

| Profile | Diátaxis | Required sections (from `profiles.yaml`) | Extra checks |
|---|---|---|---|
| `api-how-to` | how-to | Prerequisites, Verify the result | Examples must match the OpenAPI contract |
| `api-reference` | reference | — | Examples must match the OpenAPI contract |
| `user-guide` | how-to | Prerequisites, Steps, Verify the result | Commands traced to evidence |
| `configuration` | how-to | Prerequisites, Configure, Verify the configuration | Commands traced to evidence; settings in a table with defaults and allowed values |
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

## Content strategy and information architecture layer

This layer sits between an SME-approved brief and drafting. It has its own human gate.
`docflow plan new` combines the brief with the template for its output type
(`strategy.yaml`) and with what is on the live site (nav, excluded pages, existing
titles, page text). The result is `plans/<KEY>.yaml`:

- **Strategy:** purpose, reader goal, audience, reader questions, scope in and out, content
  model, voice, reuse, success measures, and maintenance.
- **IA:** nav location, page set with suggested extra pages, roles, order, H2 outlines,
  which acceptance criteria each page covers, metadata, retrieval questions, and links.
  Possible duplicates elsewhere on the site are flagged.
- **Human review:** checklist, reviewers, decision, and a change log.

**Automated IA checks** (`docflow plan validate`):

- Every acceptance criterion is assigned to an included page.
- Outlines contain the sections the profile requires.
- Task titles are verb-first and in sentence case.
- Sequence numbers are unique.
- Pages are not excluded from the site.
- Nav depth is 3 or less.
- Required links are present (for example, every deployment task links to rollback).
- Pages the template recommends are included, or the reviewer says why not.
- There are no near-duplicate titles elsewhere on the site.

The suggested strategy and IA for **user guides, installation guides, and deployment
guides**, and the step-by-step human review, are in [`plans/README.md`](../plans/README.md).
Example plans and review views for the three pilots are in `examples/plans/`.

Drafting is refused until `review.decision` is `approved`, the content lead, writer, and
SME are named, and every checklist item is done. `docs-gate` enforces the same rule on plan
PRs. The drafter receives the approved structure and must use the approved H1, H2 outline
order, links, and metadata. The **E-OUTLINE** eval reports any drift.

## DITA-aligned Markdown

Pages stay Markdown for MkDocs, but each one is written and checked as a DITA topic,
following Lightweight DITA's Markdown conventions (MDITA). The content is then structured
and reusable, and it can go through DITA-OT later without a rewrite. The rules are in
`dita.yaml` and the checks in `dita.py`.

| DITA | In the Markdown page |
|---|---|
| Topic type | `dita_type` in the plan: **task** (user, installation, deployment, and API how-to guides), **concept** (overviews, explanations), **reference** (API reference), **troubleshooting** |
| `title` | The H1 |
| `shortdesc` | The first paragraph under the H1: one or two sentences, 50 words at most. It comes from the approved plan's `shortdesc` |
| Task body | H2 sections in DITA 1.3 order: Prerequisites and Context in any order (`prereq`, `context`), then Steps (`steps`), Result (`result`), Troubleshooting or Roll back (`tasktroubleshooting`), Example (`example`), Next steps (`postreq`) |
| `steps` / `step` / `cmd` | One ordered list under Steps. Each step starts with an imperative verb (optionally after "In PowerShell,") and has exactly one action. Code, notes, and the step result are indented inside the step so the list never restarts. Steps are never headings |
| Troubleshooting body | Symptom (`condition`), Cause (`cause`), Resolution (`remedy`), repeated per problem |
| `ditamap` | `docflow plan map <KEY>` (also run by `plan start`) writes `maps/<KEY>.ditamap`. The landing page is the parent `topicref`, task pages are nested in sequence, topics are referenced as `format="mdita"` with `keys` for keyref, and a `reltable` holds the non-sequential links, such as rollback |

Where it is enforced:

- **IA plan.** Each page gets a `dita_type` and a proposed `shortdesc`. `plan validate`
  checks that outlines follow DITA order, and the review view shows both for people to
  correct.
- **Scaffolds.** New pages start with an `id`, the approved short description, the H2s in
  DITA order, and a first numbered step to fill in.
- **Drafting.** Prompt `draft_v4` gives the drafter the DITA rules and each page's
  topic type and short description.
- **Evals.** **E-DITA** scores every page in a brief: short description, element order,
  one-action steps, a single unbroken list, no steps as headings, and no procedures in
  concept or reference topics. Unmapped sections get targeted advice: alternative
  methods go to separate tasks or content tabs, tool-specific sections go to content
  tabs, and explanations go to a concept topic.
- **Any page.** `python -m docflow dita [files] [--changed-from REF]` scores pages
  without a brief. It runs on every PR as part of the advisory eval comment, and in the
  weekly maintenance report for the whole site. Set front matter `dita-type:` to override
  the detected type.

Today the published site averages about 71%. The most common gaps are a missing short
description, steps written as headings, and tool-specific sections ("PowerShell", "API
Playground") where DITA expects content tabs or separate tasks. E-DITA is advisory,
like every eval. Promote it to a guardrail once your writers agree with its findings.

## Content reuse and multi-channel output

One Markdown source builds every channel. Reuse is written once in `docs/_reuse/`, and
each channel resolves it in the way that suits its output.

| Reuse | DITA equivalent | Write in a page | Defined in |
|---|---|---|---|
| **Keys** | `keydef` / `keyref` | `{{ api.v2.port }}`. Only dotted names defined in `keys.yml` are keys, so `{{env}}` and `${{ secrets.X }}` stay as written | `docs/_reuse/keys.yml` |
| **Snippets** | `conref` | `--8<-- "prereq-local-api.md"` or one section: `--8<-- "prereq-local-api.md:token"` | `docs/_reuse/snippets/*.md`, with sections marked `--8<-- [start:name]` … `--8<-- [end:name]`. Links inside snippets start at the docs root (`/developers/...md`) and are rewritten for each page that includes them |
| **Conditional text** | profiling attributes + DITAVAL | `<!-- if platform=windows audience=admin -->` … `<!-- endif -->` (nesting allowed, no `else`) | Attributes `platform`, `audience`, `product`, `environment` in `docs/_reuse/channels.yml` |
| **Channels** | deliverables + `.ditaval` | `python -m docflow export --channel <name>` | `docs/_reuse/channels.yml`: what each channel excludes, its output format, and key overrides |

Filtering follows DITAVAL rules everywhere. Content is excluded from a channel when, for
any one attribute, every value it lists is excluded. Unconditional content is always
included.

| Channel | Output | How reuse is resolved |
|---|---|---|
| `web` | The MkDocs site (GitHub Pages) | `docflow/mkdocs_hook.py`, registered under `hooks:` in `mkdocs.yml`, expands snippets, applies conditions, and replaces keys at build time. An unknown key or missing snippet fails `mkdocs build --strict`. `DOCFLOW_CHANNEL` selects another channel |
| `rag` | Resolved Markdown for Ask SmartTouch | `docflow export --channel rag`. `docflow-verify.yml` indexes this tree, so the assistant never sees another audience's conditional content or unresolved keys |
| `pdf`, `html5`, `internal-pdf`, and any channel you add with `format: pdf` or `html5` | DITA-OT output | `docflow export --channel <name>` writes **real DITA 1.3 XML**. Each page becomes a `task`, `concept`, `reference`, or `troubleshooting` topic. Keys become `<ph keyref>` plus `keys.ditamap`; snippets become `<div conref>` into `reuse/library.dita`; conditions become `platform`/`audience`/`product`/`otherprops` (environment) attributes; and the channel gets a `.ditaval` file. DITA-OT then does the reuse itself: `site.ditamap` comes from the `mkdocs.yml` nav, and a map is built for each plan in `plans/` |

The export fits pages to DITA's strict task model (`prereq`, `context`, `steps`/`step`/`cmd`/`info`,
`result`, `tasktroubleshooting`, `example`, `postreq`). Steps written as headings are
converted to real steps. Pages that don't fit are exported as general topics, and
embedded API explorers become links to the web page. Every such case is listed in the
export summary, so the E-DITA findings tell you what to fix in the source.

```bash
python -m docflow reuse check                 # blocking in docs-gate: keys, snippets, conditions, channels
python -m docflow channels                    # list channels
python -m docflow export --channel rag        # resolved Markdown in build/channels/rag/
python -m docflow export --channel pdf --build             # DITA XML + DITA-OT PDF (needs DITA_HOME)
python -m docflow export --channel html5 --build --map DOCS-12.ditamap   # one documentation item
```

**CI.** `docflow-channels.yml` exports every DITA channel on PRs, on `main`, and on
demand. It installs Java 17 and DITA-OT 4.3.4 (cached), builds each channel with its
DITAVAL in strict mode, and uploads the PDF and HTML5 output as workflow artifacts. A PR
that produces invalid DITA fails this workflow before merge. `docs-gate` runs
`docflow reuse check`. When the library itself changes, every page is checked.

**Evals and drafting.** **E-REUSE** (advisory) flags hard-coded values that already exist as
keys, such as `8090`, `demo-token`, or `http://127.0.0.1:8090`, and copied snippet text.
Prompt `draft_v6` (v5 plus the style guide) gives the drafter the key list, the snippets and their sections, and
the condition attributes, so drafts use keys, snippets, and conditions instead of copying.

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
| **E-DITA** | Each page is a well-formed DITA topic in Markdown | Short description, DITA element order for the topic type, one ordered list of one-action steps, no procedures in concept or reference topics |
| **E-REUSE** | Single-sourcing | Changed lines that hard-code a key's value or copy a snippet's text |
| **E-OUTLINE** | The draft follows the approved IA plan | Approved H1, every outline H2 in order, approved links, and retrieval questions in front matter |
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
`.github/CODEOWNERS` with real users or teams first, including `@content-lead` for `plans/`.

### 2. Jira

Add these statuses to the documentation workflow, in this order (or rename them in
`states.yaml` → `jira_status`): Intake, Evidence, Brief Review, IA Review, Drafting, In Review, Approved,
Published, Verified, Done.

Create three **Jira Automation** rules. Each one uses the *Send web request* action:

- **When** the issue transitions to *Evidence* → POST to
  `https://api.github.com/repos/chrisjohn83/SmartTouch-Cloud-Platform/dispatches`
- **When** the issue transitions to *IA Review* → POST to the same URL
- **When** the issue transitions to *Drafting* → POST to the same URL

Headers: `Accept: application/vnd.github+json` and `Authorization: Bearer <token>`. Mark the
Authorization header as hidden. Use a fine-grained token limited to this repository with
*Contents: read & write*, which is required for `repository_dispatch`. Bodies:

```json
{"event_type": "docflow-evidence", "client_payload": {"issue": "{{issue.key}}", "title": "{{issue.summary.jsonEncode}}"}}
```

```json
{"event_type": "docflow-plan", "client_payload": {"issue": "{{issue.key}}"}}
```

```json
{"event_type": "docflow-draft", "client_payload": {"issue": "{{issue.key}}"}}
```

Until the rules exist, start the same steps by hand from the **Actions** tab with
*Run workflow* on `Docflow evidence`, `Docflow plan`, or `Docflow draft`.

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

- New profile: add it to `profiles.yaml` with its sections and guidance, map it to an
  output-type template in `strategy.yaml`, then add golden cases for it.
- New output type: add a template to `strategy.yaml` (strategy, IA page set and outlines,
  review checklist).
- New guardrail: add a rule to `guardrails.yaml`, then add at least one `expect` case and one
  `expect_absent` case to `golden/cases.yaml`.
- New prompt: add `prompts/draft_v6.md`, bump `PROMPT_VERSION` in `draft.py`, and compare
  eval scores for drafts from both versions on the same briefs before switching.
- Other products: copy `docs-gate.yml`'s jobs into a reusable workflow
  (`on: workflow_call`) in a shared repo once the pilot is stable.
- Releases: `deploy.yml` publishes every push to `main`. To publish at a target release
  instead, switch to versioned docs (for example, `mike`) and run docflow-verify after the
  release deploy.
