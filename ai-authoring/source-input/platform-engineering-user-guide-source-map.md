# Platform Engineering user-guide source map

This document defines the source pack for AI-assisted Platform Engineering
user-guide drafts. Complete every validation field with approved Engineering or
QA evidence before using this file as model input.

## Pilot topic

- Topic: Deploy a service
- Published reference: `docs/developers/deploy-release/how-to-deploy-service.md`
- Audience: SmartTouch platform engineers and service developers
- User goal: Deploy and verify a service in the development environment
- Authoring tool: MadCap Flare
- Technical owner: Platform Engineering
- Documentation owner: Technical Writing
- Product version: `[SME INPUT REQUIRED: confirm supported platform version]`
- Work item or specification: `[SME INPUT REQUIRED: add approved reference]`
- QA evidence: `[SME INPUT REQUIRED: add test run or acceptance evidence]`

## Approved-source requirements

The published topic is a documentation reference, not independent evidence of
product behaviour. Add the following approved inputs:

- current feature specification or accepted user story;
- current `stctl` command reference;
- verified GitHub Actions and Argo CD workflow;
- current Harbor image and vulnerability-scan behaviour;
- supported environments, roles, permissions, and namespaces;
- QA-tested commands with expected results;
- known errors, limitations, rollback paths, and warnings;
- approved screenshots or interface labels, when applicable.

## Platform Engineering content inventory

### Observability

| User task | Current topic | Required product evidence |
| --- | --- | --- |
| View and filter logs | `docs/developers/observability/how-to-view-logs.md` | Verified `stctl logs`, Loki, and Grafana behaviour |
| Trace a request | `docs/developers/observability/how-to-trace-request.md` | Verified tracing workflow and trace identifiers |
| Instrument a service | `docs/developers/observability/how-to-instrument-service.md` | Supported OpenTelemetry SDK and collector configuration |

### Deploy and Release

| User task | Current topic | Required product evidence |
| --- | --- | --- |
| Deploy a service | `docs/developers/deploy-release/how-to-deploy-service.md` | Verified GitHub Actions, Harbor, Argo CD, and `stctl` workflow |
| Promote a release | `docs/developers/deploy-release/how-to-promote.md` | Approved environment and production-approval process |
| Run a canary deployment | `docs/developers/deploy-release/how-to-canary-deployment.md` | Supported traffic-splitting and metric thresholds |
| Roll back a deployment | `docs/developers/deploy-release/how-to-rollback.md` | Tested emergency and Git-based rollback procedures |

### Troubleshooting

| Problem | Current topic | Required product evidence |
| --- | --- | --- |
| Deployment failure | `docs/developers/troubleshooting/why-deployment-failing.md` | Verified states, messages, diagnostic commands, and resolutions |
| Missing logs | `docs/developers/troubleshooting/why-logs-not-appearing.md` | Verified logging pipeline, delays, and recovery actions |
| Device connection failure | `docs/developers/troubleshooting/why-device-not-connecting.md` | Verified agent, certificate, network, and broker behaviour |

## Terminology and reusable content

Validate and reuse these elements consistently in MadCap Flare:

- Variables: SmartTouch product name, supported version, environment names, and
  documentation release date.
- Snippets: authentication prerequisites, role requirements, standard
  verification steps, incident warnings, and support escalation guidance.
- Conditions: developer versus platform-engineer detail, environment-specific
  guidance, and HTML5 versus PDF output.
- Metadata: persona, task, difficulty, tags, related topics, owner, reviewer,
  review cadence, and retrieval questions.

## Confidentiality review

- [ ] The source pack contains no credentials, access tokens, private keys, or
      customer information.
- [ ] Examples use approved synthetic services, devices, identifiers, and URLs.
- [ ] Security-sensitive implementation details are approved for publication.
- [ ] Roadmap and unreleased information is excluded or explicitly approved.

## Approval record

- Engineering approver: `[SME INPUT REQUIRED]`
- QA approver: `[SME INPUT REQUIRED]`
- Documentation approver: `[SME INPUT REQUIRED]`
- Approval date: `[SME INPUT REQUIRED]`
