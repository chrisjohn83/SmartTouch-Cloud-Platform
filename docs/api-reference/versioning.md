---
title: API versioning and deprecation
description: How SmartTouch numbers API v2 releases, what counts as a breaking change, and how long deprecated operations keep working.
---

# API versioning and deprecation

The SmartTouch Device, Deployment, and Audit Log APIs share one contract version, shown
as `info.version` in each OpenAPI document and returned by `GET /health`. The version
follows semantic versioning: `MAJOR.MINOR.PATCH`.

## What each part of the version means

| Change | Example | Version |
|---|---|---|
| Documentation only: descriptions, summaries, and examples | A clearer description of `limit` | Patch: 2.1.0 → 2.1.1 |
| Additive: a new operation, an optional parameter or field, a new error response | `GET /v2/devices` accepts a new optional filter | Minor: 2.1.1 → 2.2.0 |
| Deprecation: an operation that's going away, with its replacement | See [Deprecation](#deprecation) | Minor |
| Correction: the contract now describes what the service already returned | Validation errors declared as Problem Details | Minor |
| Breaking: a removed field, a new required input, a tighter limit, a changed type | Removing `fleet` from `Device` | A new major API (`/v3`) |

The paths carry the major version, so a breaking change never reaches `/v2`. Your client
keeps working across every 2.x release.

## Breaking changes

SmartTouch checks every change to the contract against the previous release with
[oasdiff](https://github.com/oasdiff/oasdiff). A change that could break a working client
doesn't ship in API v2. The only exception is a correction: the contract described
something the service never did, and the API owner records the reason in the
contract's approval list. The changelog lists each correction under **Corrections**.

## Deprecation

When an operation is going away, its reference page says so, with three dates and names:

- **Since**: the version that deprecated it.
- **Sunset**: the date when it stops working, at least 90 days after the deprecation.
- **Replacement**: the operation to use instead.

The operation keeps working until its sunset date. In the OpenAPI document, it has
`deprecated: true`, `x-sunset`, and `x-replacement`, so code generators can warn you.

## Where to find what changed

The [API changelog](changelog.md) lists every release, newest first.
