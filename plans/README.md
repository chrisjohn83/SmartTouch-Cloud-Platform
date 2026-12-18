# Content strategy and information architecture plans

One YAML file per Jira issue: `plans/<JIRA-KEY>.yaml`. A plan is the **Content Strategy
and Information Architecture (IA) layer** between an SME-approved brief and drafting:

```text
Brief Review (SME) ──► IA Review (content lead, writer, SME) ──► Drafting ──► In Review ──► Publish ──► Verify
                        plans/<KEY>.yaml, proposed by docflow,
                        corrected and approved by people
```

`docflow plan new <KEY>` proposes the plan from the brief and the template for its output
type (`docflow/strategy.yaml`). It also reads the live site: the `mkdocs.yml` nav, pages
excluded from the build, existing titles (to catch duplicates), and current page text (to
assign acceptance criteria). People correct the plan in the PR. Drafting is refused until
the plan is approved.

## What a plan contains

| Part | Contents |
|---|---|
| `strategy` | Purpose, reader goal, audience and assumptions, reader questions, scope in and out, content model, voice and style, reuse, success measures, maintenance (owner, cadence, triggers) |
| `ia.pages` | For every page: `include`, title, role (overview, task, troubleshooting, explanation), DITA topic type (`dita_type`) and short description (`shortdesc`), `sequence`, purpose, H2 `outline`, `covers` (acceptance criteria assigned here), nav status and location, metadata, retrieval questions, `links_to` |
| `ia` (rest) | Folder, file naming pattern, naming and linking rules, required links, and possible duplicates elsewhere on the site |
| `review` | Decision (`pending`, `changes_requested`, `approved`), `assigned` reviewers, signed `reviewers` (content lead, writer, SME; empty until each person signs), checklist, `changes` (one line per structural edit), `notes` |

## Suggested content strategy and IA by output type

### User guide (profiles `user-guide`, `api-how-to`, `tutorial`, `troubleshooting`)

**Strategy.** Help a reader complete one real task end to end and confirm that it worked.
Readers have finished onboarding and usually arrive from search or Ask SmartTouch. Each
page answers "How do I…?", "What do I need first?", "How do I know it worked?", and "What
next?". Concepts, field-level API detail, and setup are out of scope and get linked. Write
in the second person with imperative steps, UI labels in bold, and one action per step
followed by its result. Measure success by SmartTouch citing the page for the task, fewer
support questions about it, and no zero-result searches. The feature team writer reviews
it quarterly and after UI or API changes.

**IA.** Group tasks by user goal, not by screen or API, under **Guides → <goal>**. Each
goal gets a landing `index.md` (What you can do, Before you begin, Tasks, Related) and one
task per page, named `NN-verb-object.md` (for example `01-register-device.md`). Each task
page follows Goal → Prerequisites → Steps → Verify the result → Troubleshooting → Next
steps. It links to the next task, back to the landing page, and once to the related
reference or concept.

*In this repository,* the "Test Device API" and "Test Deployment API" sections are user
guides organised by API. When they grow, consider regrouping them by goal ("Manage
devices", "Deploy services").

### Installation guide (profile `installation`)

**Strategy.** Take a reader from a clean machine to a verified, working installation, with
clear upgrade, uninstall, and recovery paths. Readers are often new, so the guide makes
the choice for them: one recommended path and a support matrix. In scope: supported
platforms, pinned prerequisites, install, minimum configuration, verify, upgrade,
uninstall, and troubleshooting. Out of scope: daily use and production deployment. Every
command is copy-pasteable and pinned (never `latest`), and every step shows its expected
output. Keep versions in one place (consider `pymdownx.snippets`). Title troubleshooting
entries with the exact error text. Measure how many readers reach "Verify the
installation", installation tickets per release, and whether the commands still run in
CI. Review at every release.

**IA.** Under **Getting Started → Install <product>** (or **Set up <environment>**): a
landing page (What you will install, Supported platforms, Choose your path, Next steps),
then sequenced pages:

1. Check system requirements
2. Install
3. Configure (optional)
4. Verify the installation
5. Upgrade (optional)
6. Uninstall (optional)
7. Troubleshoot installation

Use content tabs (already enabled through `pymdownx.tabbed`) when platforms differ in a
few commands, and separate pages when most steps differ. The last page links to the first
user-guide task.

*In this repository,* `windows-local-development` (published) and
`set-up-local-development` (excluded) overlap, and the plan flags that. The Windows
setup pages have no system requirements, verification, or troubleshooting pages yet; the
DOCS-2 plan suggests them.

### Deployment guide (profile `deployment`)

**Strategy.** Let a service team release safely, prove the release is healthy, and roll
back fast. Readers are developers, release engineers, and on-call engineers who are often
under time pressure, so rollback must be one click from every deployment page. In scope:
environments and access, a pre-deployment checklist, deploy, verify, promote, roll back,
canary, and runbook-style troubleshooting. Pipeline internals go on one explanation page.
Name the environment in every command, put a warning before every destructive step, and
state the expected output and wait time for every check. Keep environment details in one
table and rollback steps in one page, linked rather than copied. Measure rollback time,
incidents traced to documentation gaps, and whether SmartTouch cites the rollback page.
Review monthly and after pipeline changes or incident reviews.

**IA.** Under **Deploy and Release**:

- How deployment works (explanation)
- Before you deploy
- Deploy a service
- Verify a deployment
- Promote to the next environment
- Roll back a deployment
- Run a canary deployment
- Troubleshoot deployments

Task titles start with verbs. Keep the existing `how-to-*.md` file names so links and RAG
citations stay stable. Every task links to the rollback page.

*In this repository,* the whole `deploy-release` folder is excluded in `mkdocs.yml`, so
none of it is published or retrievable. Its titles are questions ("How do I deploy a
service?"). The DOCS-3 plan flags both, and suggests the missing explanation, checklist,
and troubleshooting pages.

## Human review: verify and correct the structure

The plan PR's description, and a comment that CI refreshes on every push, show the
**review view**: the strategy table, a navigation tree with page states (new, not in nav,
excluded), each page's outline and assigned criteria, suggested pages, automated checks,
and the checklist. To review:

1. **Check the strategy.** Are the audience, scope, success measures, and owner right?
   Edit `strategy`.
2. **Check the page set.** Turn on suggested pages with `include: true`, or say why not in
   `review.notes`. Add, remove, rename, or reorder pages (`title`, `sequence`, `path`).
3. **Check each page.** Fix the `purpose`, the DITA `dita_type` and `shortdesc`, and the H2 `outline`, which must follow DITA order for the topic type. Move acceptance criteria
   between pages in `covers`. Adjust `links_to`, metadata, and `retrieval_questions`.
4. **Resolve the flags.** Excluded pages, duplicates, and titles that are not verb-first
   or not sentence case.
5. **Record what you changed** in `review.changes`, one line per change. The drafter is
   told to keep these decisions.
6. **Approve.** Name the `content_lead`, `writer`, and `sme` in `review.reviewers`, set
   each checklist item to `done: true`, and set `review.decision: approved`. Use
   `changes_requested` to send it back.
7. **Merge, then move Jira to Drafting.** `docs-gate` only passes a plan that is valid
   and fully approved, and CODEOWNERS requires the content lead.

## Get started with drafting

When Jira moves to **Drafting**, `docflow-draft.yml` runs `docflow plan start <KEY>`:

- It refuses unless the plan is approved.
- It syncs the brief's page list to the plan's included pages.
- It creates skeleton pages for new pages: front matter with an `id`, the H1, the
  approved short description, every outline H2 in DITA order, a first numbered step, and
  comments that say what to cover and what to link.
- It writes the DITA map, `maps/<KEY>.ditamap`.
- It prints the `mkdocs.yml` nav entries to add.

The AI drafter then writes to that structure, and the **E-OUTLINE** eval reports any page
that drifts from it. Writers who prefer to write by hand can run the same command locally
and start from the skeletons.

Example plans and review views for the three pilots are in `docflow/examples/plans/`, and
their DITA maps are in `docflow/examples/maps/`. See "DITA-aligned Markdown" in
`docflow/README.md` for the topic rules.
