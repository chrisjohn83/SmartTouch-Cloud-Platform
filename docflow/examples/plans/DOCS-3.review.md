## Content strategy and IA review: DOCS-3 (deployment)

Edit `plans/DOCS-3.yaml` in this PR to correct anything below. CI re-checks the plan and updates this view on every push. Drafting starts only after the review decision is `approved`.

### Content strategy

**Purpose:** Let a service team release a change to an environment safely, prove it is healthy, and roll it back fast when it is not.  
**Reader goal:** Deploy a new version of a SmartTouch service to dev through the GitOps pipeline, verify it, and roll it back if verification fails.  
**Audience:** developer; Service developers, release engineers, and on-call engineers. Often under time pressure; rollback must be findable in seconds.

| | |
|---|---|
| Reader questions | What must be true before I deploy?<br>What is the exact sequence for this environment?<br>How do I know the deployment is healthy?<br>How do I roll back right now?<br>How do I promote to the next environment? |
| In scope | Environments and access, a pre-deployment checklist, and the deployment procedure.<br>Verification and health checks, promotion, rollback, and canary releases.<br>Deployment troubleshooting written as a runbook. |
| Out of scope | Internals of the CI/CD pipeline (one explanation page, linked).<br>Installing developer tools (link to the installation guide).<br>Writing service code or configuration reference (link to reference pages). |
| Content model | One explanation page for how deployment works, a pre-deployment checklist, then one task page per action (deploy, verify, promote, roll back, canary) and a runbook-style troubleshooting page. Rollback is reachable in one click from every deployment page. |
| Voice and style | Name the target environment in every command and heading where it matters.<br>Put a warning admonition before every step that deletes, overwrites, or restarts something.<br>State the expected output and the time to wait for every verification step. |
| Reuse | Environment names, URLs, and approval rules live in one table, linked from each task.<br>Rollback steps are written once and linked, never copied into other pages. |
| Success measures | Time to roll back during an incident (ask on-call after incidents).<br>Deployment incidents traced to missing or wrong documentation.<br>SmartTouch answers "how do I roll back" with a citation to the rollback page. |
| Maintenance | Owner TODO-writer, monthly review; triggers: Pipeline or GitOps change, new environment, incident review action item |

### Information architecture

Folder `docs/developers/deploy-release`. Proposed navigation:

```text
Deploy and Release
  └─ How do I deploy a service?  (how-to-deploy-service.md)  [EXCLUDED from site]
  └─ How do I roll back a deployment?  (how-to-rollback.md)  [EXCLUDED from site]
```

#### - · How do I deploy a service?  `docs/developers/deploy-release/how-to-deploy-service.md`

*task* · DITA **task** — Release a new version of a service to one environment.

Short description: SmartTouch uses a GitOps deployment model.

Outline: Prerequisites → Steps → Validation → Roll back → Troubleshooting

Covers: Update the image tag in the service's smarttouch.yaml; Open and merge a pull request to trigger the pipeline; Monitor the rollout with stctl status --env dev; Verify the deployment with stctl remote-access probe

Retrieval questions: How do I deploy a service on SmartTouch?; How do I deploy the Remote Access Service?; How do I trigger a deployment with GitHub Actions?; How does Argo CD deploy my service?

Links to: `how-to-rollback.md`

#### - · How do I roll back a deployment?  `docs/developers/deploy-release/how-to-rollback.md`

*task* · DITA **task** — Return a service to its last known-good version quickly.

Short description: SmartTouch provides two rollback methods.

Outline: When to roll back → Prerequisites → Steps → Validation → Troubleshooting

Covers: Roll back by reverting the pull request or with stctl rollback

Retrieval questions: How do I roll back a deployment on SmartTouch?; How do I revert the Remote Access Service to the previous version?; How do I undo a bad deployment?; What is the fastest way to roll back on SmartTouch?

### Suggested pages (set `include: true` to add)

- **How deployment works** `docs/developers/deploy-release/how-deployment-works.md`: Explain the pipeline from merge to running service so the tasks make sense. _(suggested by the deployment guide template (recommended))_
- **Before you deploy** `docs/developers/deploy-release/before-you-deploy.md`: Check access, approvals, and health before starting a deployment. _(suggested by the deployment guide template (recommended))_
- **Verify a deployment** `docs/developers/deploy-release/how-to-verify-deployment.md`: Confirm a deployment is healthy with defined checks and wait times. _(suggested by the deployment guide template)_
- **Promote to the next environment** `docs/developers/deploy-release/how-to-promote.md`: Move a verified release from one environment to the next. _(existing page, not in this brief; suggested by the deployment guide template)_
- **Run a canary deployment** `docs/developers/deploy-release/how-to-canary-deployment.md`: Release to a slice of traffic, observe, then promote or cancel. _(existing page, not in this brief; suggested by the deployment guide template)_
- **Troubleshoot deployments** `docs/developers/deploy-release/troubleshoot-deployments.md`: Diagnose and fix failed or stuck deployments, runbook style. _(suggested by the deployment guide template (recommended))_

### Checks

- ⚠️ **IA** `docs/developers/deploy-release/how-to-deploy-service.md`: task title should start with a verb: “How do I deploy a service?”
- ⚠️ **IA** `docs/developers/deploy-release/how-to-deploy-service.md`: this page is excluded from the site in mkdocs.yml; readers and SmartTouch will not see it
- ⚠️ **IA** `docs/developers/deploy-release/how-to-rollback.md`: task title should start with a verb: “How do I roll back a deployment?”
- ⚠️ **IA** `docs/developers/deploy-release/how-to-rollback.md`: this page is excluded from the site in mkdocs.yml; readers and SmartTouch will not see it
- ⚠️ **IA** `docs/developers/deploy-release/how-deployment-works.md`: the deployment guide template recommends this page; include it or say why not in review.notes
- ⚠️ **IA** `docs/developers/deploy-release/before-you-deploy.md`: the deployment guide template recommends this page; include it or say why not in review.notes
- ⚠️ **IA** `docs/developers/deploy-release/troubleshoot-deployments.md`: the deployment guide template recommends this page; include it or say why not in review.notes
- ⚠️ **IA** `docs/developers/deploy-release/how-to-verify-deployment.md`: similar to existing page docs/developers/get-started/windows-deployment-api/03-verify-deployment.md (“Verify the deployment”); link, merge, or explain in review.notes

### Human review

Decision: **pending**. Reviewers: content lead `unassigned`, writer `TODO-writer`, sme `TODO-sme`

- [ ] (strategy) Environments, approvals, and access rules are confirmed by the SME.
- [ ] (strategy) Rollback is in scope and can be reached in one click from every deployment page.
- [ ] (strategy) Risky steps are identified so they get warnings.
- [ ] (strategy) Success measures include rollback time or incident follow-up.
- [ ] (ia) The section appears in the published navigation (not excluded in mkdocs.yml).
- [ ] (ia) The page set covers deploy, verify, roll back, and troubleshoot.
- [ ] (ia) Explanation is separated from tasks.
- [ ] (ia) Every acceptance criterion (must_cover) is assigned to a page.
- [ ] (ia) Existing file names are kept, or redirects are planned.

**How to review**

1. Correct the strategy, page set, titles, outlines, order (`sequence`), `covers`, and links directly in the YAML.
2. Turn suggested pages on with `include: true`, or explain in `review.notes` why they are not needed.
3. Record each structural change in `review.changes` (one line each) so the drafter and future readers know why.
4. Tick each checklist item (`done: true`), fill in `review.reviewers`, and set `review.decision: approved`.
5. Merge this PR, then move the Jira issue to **Drafting**. The draft follows this approved structure.
