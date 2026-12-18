# AI-assisted authoring policy

## Purpose

AI may accelerate first-draft creation and quality review for SmartTouch user
guides. A qualified human remains responsible for technical accuracy, editorial
quality, approval, and publication.

## Approved inputs

- Approved product specifications and work items
- Engineering and QA notes approved for documentation use
- Verified user-interface labels and procedures
- Existing published SmartTouch documentation
- Approved terminology and style guidance

## Prohibited inputs

- Passwords, API keys, access tokens, certificates, or private keys
- Customer, personal, financial, or production data
- Security-sensitive implementation details not approved for publication
- Confidential roadmap information or unapproved product claims
- Third-party copyrighted content without permission

## Required controls

1. Generate drafts only in `ai-authoring/drafts/`.
2. Use the controlled prompt in `prompts/user-guide.md`.
3. Record the source files, model, prompt version, and document owners in the
   draft front matter.
4. Preserve uncertainty as `[SME INPUT REQUIRED]`; never ask the model to fill
   gaps from general knowledge.
5. Validate all steps, labels, permissions, results, warnings, and recovery
   guidance against the product.
6. Obtain technical and editorial approval through a pull request.
7. Move content into `docs/` only after approval and set `review_status` to
   `approved`.
8. Ingest content into SmartTouch search or RAG systems only after publication.

## Accountability

- Technical Writing owns clarity, structure, terminology, accessibility, and
  evidence of review.
- Engineering or QA owns confirmation of product behaviour and technical facts.
- The pull-request approvers own the publication decision.
- The AI model does not own or approve content.

## Audit information

Retain the following in Git history or pull-request records:

- Approved sources
- Prompt version
- Model identifier
- AI-assisted status
- Technical reviewer
- Editorial reviewer
- Validation date and product version
