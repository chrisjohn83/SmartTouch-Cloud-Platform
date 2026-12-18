## Content strategy and IA review: DOCS-1 (user-guide)

Edit `plans/DOCS-1.yaml` in this PR to correct anything below. CI re-checks the plan and updates this view on every push. Drafting starts only after the review decision is `approved`.

### Content strategy

**Purpose:** Help a reader complete one real product task end to end and confirm that it worked.  
**Reader goal:** Register a test device with Device API V2, inspect it, and confirm its agent status from Windows PowerShell or the API Playground.  
**Audience:** developer; Has finished onboarding and can sign in, reach the portal, and use PowerShell or a shell. Arrives from search, the Ask SmartTouch assistant, or a link in another task.

| | |
|---|---|
| Reader questions | How do I do this task?<br>What do I need before I start?<br>How do I know it worked?<br>What do I do next, or if it fails? |
| In scope | One goal per page, written as numbered steps with the expected result of each step.<br>The exact UI labels, commands, and values needed for this task. |
| Out of scope | Concepts and background (link to an explanation page).<br>Field-by-field API detail (link to the API reference).<br>Installation and environment setup (link to the installation guide). |
| Content model | Task topics grouped by the user's goal (for example "Manage devices"), not by screen or by API. Each goal has a short landing page that lists its tasks in order. |
| Voice and style | Second person, present tense, imperative steps ("Select **Authorize**.").<br>UI labels in bold; commands, values, and file names in code format.<br>One action per step, followed by what the reader sees. |
| Reuse | Shared prerequisites (token, local API running) live on one page and are linked, not copied. |
| Success measures | The brief's verify question is answered by SmartTouch with a citation to the page.<br>Fewer support questions tagged with this task.<br>No zero-result searches for the task's main keywords. |
| Maintenance | Owner TODO-writer, quarterly review; triggers: UI or workflow change in a release, API version change, support ticket trend |

### Information architecture

Folder `docs/developers/get-started/windows-device-api`. Proposed navigation:

```text
Getting Started > Test Device API
  └─ Register a test device  (01-register-device.md)
  └─ Inspect device details  (02-inspect-device.md)
  └─ Verify device agent status  (03-verify-agent-status.md)
  └─ Test the Device API on Windows  (index.md)
```

#### 1 · Register a test device  `docs/developers/get-started/windows-device-api/01-register-device.md`

*task* · DITA **task** — Help the reader register a test device.

Short description: (missing)

Outline: Goal → Prerequisites → Steps → Verify the result → Troubleshooting → Next steps

Covers: Register a device with POST /v2/devices and the required id and display_name fields

Retrieval questions: How do I register a test device?

Links to: `02-inspect-device.md`, `index.md`

#### 2 · Inspect device details  `docs/developers/get-started/windows-device-api/02-inspect-device.md`

*task* · DITA **task** — Help the reader inspect device details.

Short description: (missing)

Outline: Goal → Prerequisites → Steps → Verify the result → Troubleshooting → Next steps

Covers: Inspect the device with GET /v2/devices/{device_id}

Retrieval questions: How do I inspect device details?

Links to: `03-verify-agent-status.md`, `index.md`

#### 3 · Verify device agent status  `docs/developers/get-started/windows-device-api/03-verify-agent-status.md`

*task* · DITA **task** — Help the reader verify device agent status.

Short description: (missing)

Outline: Goal → Prerequisites → Steps → Verify the result → Troubleshooting → Next steps

Covers: Check agent status with GET /v2/devices/{device_id}/agent-status; Explain why a new sandbox device starts with agent_status unknown

Retrieval questions: How do I verify device agent status?

Links to: `index.md`

#### - · Test the Device API on Windows  `docs/developers/get-started/windows-device-api/index.md`

*overview* · DITA **concept** — Orient readers and list the user guide pages in order.

Short description: Use PowerShell or the V2 API Playground to register and inspect devices in the local sandbox.

Outline: What you can do → Before you begin → Tasks → Related

Links to: `01-register-device.md`, `02-inspect-device.md`, `03-verify-agent-status.md`

### Checks

- ℹ️ **IA** `docs/developers/get-started/windows-device-api/index.md`: use sentence case for the title (capitalised: Device): “Test the Device API on Windows”
- ⚠️ **IA** `docs/developers/get-started/windows-device-api/01-register-device.md`: add a `shortdesc`: the one-paragraph DITA short description under the title
- ℹ️ **IA** `docs/developers/get-started/windows-device-api/01-register-device.md`: add a second retrieval question so readers and SmartTouch find this page
- ⚠️ **IA** `docs/developers/get-started/windows-device-api/02-inspect-device.md`: add a `shortdesc`: the one-paragraph DITA short description under the title
- ℹ️ **IA** `docs/developers/get-started/windows-device-api/02-inspect-device.md`: add a second retrieval question so readers and SmartTouch find this page
- ⚠️ **IA** `docs/developers/get-started/windows-device-api/03-verify-agent-status.md`: add a `shortdesc`: the one-paragraph DITA short description under the title
- ℹ️ **IA** `docs/developers/get-started/windows-device-api/03-verify-agent-status.md`: add a second retrieval question so readers and SmartTouch find this page
- ⚠️ **IA** `docs/developers/get-started/windows-device-api/index.md`: similar to existing page docs/developers/get-started/windows-deployment-api/index.md (“Test the Deployment API on Windows”); link, merge, or explain in review.notes

### Human review

Decision: **pending**. Reviewers: content lead `unassigned`, writer `TODO-writer`, sme `TODO-sme`

- [ ] (strategy) The audience and their starting point are right.
- [ ] (strategy) The reader task matches a real user goal (not a screen or an API endpoint).
- [ ] (strategy) Scope in and out is right; out-of-scope content is linked, not repeated.
- [ ] (strategy) Success measures are ones we can actually check.
- [ ] (ia) The goal group and nav location are where readers will look for it.
- [ ] (ia) There is one task per page and no page duplicates an existing one.
- [ ] (ia) Page titles and order follow the reader's workflow.
- [ ] (ia) Every acceptance criterion (must_cover) is assigned to a page.
- [ ] (ia) Outlines, metadata, and retrieval questions are right for each page.

**How to review**

1. Correct the strategy, page set, titles, outlines, order (`sequence`), `covers`, and links directly in the YAML.
2. Turn suggested pages on with `include: true`, or explain in `review.notes` why they are not needed.
3. Record each structural change in `review.changes` (one line each) so the drafter and future readers know why.
4. Tick each checklist item (`done: true`), fill in `review.reviewers`, and set `review.decision: approved`.
5. Merge this PR, then move the Jira issue to **Drafting**. The draft follows this approved structure.
