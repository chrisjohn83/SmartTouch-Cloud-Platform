---
title: API changelog
description: What changed in each release of the SmartTouch Device, Deployment, and Audit Log APIs v2.
---

# API changelog

Every release of the SmartTouch APIs v2, newest first. To learn how releases are
numbered, see [API versioning and deprecation](versioning.md).

## 2.1.0 (2026-12-16)

### Corrections

Validation errors (`422`) are now declared as Problem Details
(`application/problem+json`), which is what the service has always returned: `detail` is a
string, and each field that failed validation is in `errors`, with its `location` and
`message`. Your client needs a change only if it was generated from the 2.0.0 contract and
reads `detail` as a list.

### Added

- Every operation declares the errors that it can return: `401` without a valid bearer
  token, `404` for an unknown device, service, revision, canary, or audit event, `409` when
  a device ID is already registered, and `400` for an invalid or expired `cursor`.
- Error responses share one schema, `ProblemDetail`.

### Documentation

- Descriptions for every operation, parameter, request body, and field.
- Examples for every operation, from the sandbox's sample data. The playground opens with
  these values and the sandbox token already filled in.
- Operations that have nothing to validate no longer declare `422`.

## 2.0.0 (2026-11-02)

The first release of the Device, Deployment, and Audit Log APIs v2: explicit device
registration, cursor pagination, labels, request IDs, canary releases, and Problem Details
errors.
