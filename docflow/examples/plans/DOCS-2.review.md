## Content strategy and IA review: DOCS-2 (installation)

Edit `plans/DOCS-2.yaml` in this PR to correct anything below. CI re-checks the plan and updates this view on every push. Drafting starts only after the review decision is `approved`.

### Content strategy

**Purpose:** Take a reader from a clean machine to a verified, working installation on a supported platform, with a clear way to upgrade, uninstall, and recover from errors.  
**Reader goal:** Install the API and documentation tools on Windows, start the V2 API and the docs portal locally, and confirm both respond.  
**Audience:** developer; New developer or administrator, often on their first day. May not know which platform or version to choose, so the guide must decide for them.

| | |
|---|---|
| Reader questions | Is my system supported, and what exact versions do I need?<br>Which commands do I run, in what order?<br>How do I verify that the installation works?<br>How do I upgrade or uninstall it later?<br>What do I do when a step fails? |
| In scope | Supported platforms and a version support matrix.<br>Prerequisites with exact, pinned versions.<br>Installation, minimum configuration, and verification.<br>Upgrade, uninstall, and installation troubleshooting. |
| Out of scope | Day-to-day use of the product (link to user guides).<br>Production or cluster deployment (link to the deployment guide).<br>Concepts beyond one sentence of context. |
| Content model | One landing page with the support matrix and a path chooser, then sequenced pages. Use content tabs (pymdownx.tabbed is enabled) when platforms differ in a few commands; use separate pages per platform when most steps differ. |
| Voice and style | Every command is copy-pasteable and pinned to a version; never "latest".<br>Each step ends with the exact output that shows it worked.<br>Name the platform at the top of every platform-specific block. |
| Reuse | Keep versions in one place (consider enabling pymdownx.snippets) so a release changes them once.<br>Troubleshooting entries use the exact error text as their heading so search and RAG find them. |
| Success measures | Readers reach "Verify the installation" successfully (track drop-off and support questions).<br>Installation failure tickets per release go down.<br>Commands in the guide run unchanged in CI on each supported platform. |
| Maintenance | Owner TODO-writer, every release review; triggers: New release or dependency version, new or retired platform, installer change |

### Information architecture

Folder `docs/developers/get-started/windows-local-development`. Proposed navigation:

```text
Getting Started > Set Up Local Development
  └─ Set up Windows API tools  (01-set-up-api-tools.md)
  └─ Run the portal and API locally  (03-run-portal-and-api.md)
  └─ Set up local development on Windows  (index.md)
```

#### 1 · Set up Windows API tools  `docs/developers/get-started/windows-local-development/01-set-up-api-tools.md`

*task* · DITA **task** — Prepare a native Windows PowerShell environment for the SmartTouch documentation portal and runnable V2 API sandbox.

Short description: Prepare a native Windows PowerShell environment for the SmartTouch documentation portal and runnable V2 API sandbox.

Outline: Prerequisites → Steps → Verify the installation → Troubleshooting

Covers: Supported Windows and Python versions; Create and activate the Python virtual environment; Install pinned dependencies from requirements.txt; Set SMARTTOUCH_API_V2_TOKEN to demo-token; Troubleshoot a port that is already in use

Retrieval questions: How do I set up Windows API tools?

Links to: `03-run-portal-and-api.md`, `index.md`

#### 3 · Run the portal and API locally  `docs/developers/get-started/windows-local-development/03-run-portal-and-api.md`

*task* · DITA **task** — Run the API and MkDocs in two PowerShell terminals.

Short description: Run the API and MkDocs in two PowerShell terminals.

Outline: Prerequisites → Steps → Verify the installation → Troubleshooting

Covers: Start the API with uvicorn on port 8090; Verify the API with the /health endpoint; Start the portal with mkdocs serve on port 8001

Retrieval questions: How do I run the portal and API locally?

Links to: `index.md`

#### - · Set up local development on Windows  `docs/developers/get-started/windows-local-development/index.md`

*overview* · DITA **concept** — Orient readers and list the installation guide pages in order.

Short description: This journey uses native Windows PowerShell.

Outline: What you will install → Supported platforms → Choose your path → Next steps

Links to: `01-set-up-api-tools.md`, `03-run-portal-and-api.md`

### Suggested pages (set `include: true` to add)

- **Check system requirements** `docs/developers/get-started/windows-local-development/04-system-requirements.md`: Confirm the machine meets every prerequisite before installing. _(suggested by the installation guide template (recommended))_
- **Install the local development tools** `docs/developers/get-started/windows-local-development/05-install.md`: Install the pinned version of every component. _(suggested by the installation guide template (recommended))_
- **Configure the local development tools** `docs/developers/get-started/windows-local-development/06-configure.md`: Apply the minimum configuration needed for a first run. _(suggested by the installation guide template)_
- **Verify the installation** `docs/developers/get-started/windows-local-development/07-verify-installation.md`: Prove the installation works end to end with one known-good check. _(suggested by the installation guide template (recommended))_
- **Upgrade the local development tools** `docs/developers/get-started/windows-local-development/08-upgrade.md`: Move to a newer pinned version safely. _(suggested by the installation guide template)_
- **Uninstall the local development tools** `docs/developers/get-started/windows-local-development/09-uninstall.md`: Remove every installed component and its configuration. _(suggested by the installation guide template)_
- **Troubleshoot installation** `docs/developers/get-started/windows-local-development/10-troubleshoot-installation.md`: Fix the errors readers actually hit during installation. _(suggested by the installation guide template (recommended))_

### Checks

- ℹ️ **IA** `docs/developers/get-started/windows-local-development/01-set-up-api-tools.md`: add a second retrieval question so readers and SmartTouch find this page
- ℹ️ **IA** `docs/developers/get-started/windows-local-development/03-run-portal-and-api.md`: add a second retrieval question so readers and SmartTouch find this page
- ⚠️ **IA** `docs/developers/get-started/windows-local-development/04-system-requirements.md`: the installation guide template recommends this page; include it or say why not in review.notes
- ⚠️ **IA** `docs/developers/get-started/windows-local-development/05-install.md`: the installation guide template recommends this page; include it or say why not in review.notes
- ⚠️ **IA** `docs/developers/get-started/windows-local-development/07-verify-installation.md`: the installation guide template recommends this page; include it or say why not in review.notes
- ⚠️ **IA** `docs/developers/get-started/windows-local-development/10-troubleshoot-installation.md`: the installation guide template recommends this page; include it or say why not in review.notes
- ⚠️ **IA** `docs/developers/get-started/windows-local-development/index.md`: similar to existing page docs/developers/get-started/set-up-local-development/index.md (“Set up local development”); link, merge, or explain in review.notes

### Human review

Decision: **pending**. Reviewers: content lead `unassigned`, writer `TODO-writer`, sme `TODO-sme`

- [ ] (strategy) The supported platforms and versions are confirmed by the SME.
- [ ] (strategy) The guide decides for the reader (one recommended path) instead of listing options.
- [ ] (strategy) Upgrade and uninstall are in scope, or the plan explains why not.
- [ ] (strategy) Success measures include a check that the commands still run.
- [ ] (ia) The page set covers requirements, install, verify, and troubleshooting.
- [ ] (ia) Tabs versus separate pages is the right choice for how much the platforms differ.
- [ ] (ia) The sequence matches the order a new reader must follow.
- [ ] (ia) Every acceptance criterion (must_cover) is assigned to a page.
- [ ] (ia) No other installation or setup section duplicates this one (merge or redirect if so).

**How to review**

1. Correct the strategy, page set, titles, outlines, order (`sequence`), `covers`, and links directly in the YAML.
2. Turn suggested pages on with `include: true`, or explain in `review.notes` why they are not needed.
3. Record each structural change in `review.changes` (one line each) so the drafter and future readers know why.
4. Tick each checklist item (`done: true`), fill in `review.reviewers`, and set `review.decision: approved`.
5. Merge this PR, then move the Jira issue to **Drafting**. The draft follows this approved structure.
