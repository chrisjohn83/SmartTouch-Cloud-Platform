"""The one place the API v2 contract version is set.

Semantic versioning for the contract (policy: docs/api-reference/versioning.md):
  MAJOR  a breaking change, released as a new major API (v3)
  MINOR  an additive change, or an approved correction that documents behaviour the
         service already had
  PATCH  documentation only: descriptions, summaries, and examples

`python -m docflow api version` checks every pull request against this policy.
"""

API_VERSION = "2.1.0"
