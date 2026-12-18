# SmartTouch AI-assisted user-guide authoring

This workflow creates first drafts of SmartTouch user-guide topics from approved
product inputs. AI output is stored outside `docs/` until a writer and a
technical reviewer validate it.

For the applied 12-step workflow covering the SmartTouch Platform Engineering
user guide, see
`../docs/developers/platform-engineering/ai-assisted-authoring-workflow.md`.

## Workflow

1. Copy `source-input/user-guide-feature-notes.template.md` and complete it with
   approved product information.
2. Generate a draft with the controlled prompt.
3. Resolve every `[SME INPUT REQUIRED]` marker.
4. Test the procedure against the SmartTouch product.
5. Run the automated validator and existing documentation checks.
6. Open a pull request and obtain technical and editorial approval.
7. Move the approved topic into `docs/`, change `review_status` to `approved`,
   and publish it through the existing MkDocs workflow.

The AI model never publishes documentation and must not be given credentials,
customer data, production data, or unapproved roadmap information.

## Install

From the repository root:

```powershell
python -m pip install -r ai-authoring/requirements.txt
```

Set the API key in the current shell. Do not save it in the repository.

```powershell
$env:OPENAI_API_KEY = "<your-key>"
```

## Generate a draft

```powershell
python ai-authoring/generate_user_guide.py `
  --source ai-authoring/source-input/connect-device-notes.md `
  --output ai-authoring/drafts/connect-a-device.md `
  --title "Connect a device" `
  --audience "SmartTouch administrators" `
  --task "Connect and verify a new device" `
  --doc-owner "Technical Writing" `
  --technical-owner "Device Engineering"
```

The generator refuses to write into `docs/`. This ensures that generated text
cannot bypass human review.

The generated Markdown is a controlled staging format. For the MadCap Flare
workflow, transfer the validated structure into a Flare topic created from the
approved user-guide topic template. Do not treat the generated Markdown as a
publishable Flare topic.

## Generate a Platform Engineering pilot

The initial pilot targets the existing **Deploy a service** user-guide topic.
Complete the Platform Engineering source map before generating the draft:

```powershell
python ai-authoring/generate_user_guide.py `
  --prompt ai-authoring/prompts/platform-engineering-user-guide.md `
  --source ai-authoring/source-input/platform-engineering-user-guide-source-map.md `
  --output ai-authoring/drafts/deploy-a-service.md `
  --title "Deploy a service" `
  --audience "SmartTouch platform engineers" `
  --task "Deploy and verify a service in the development environment" `
  --doc-owner "Technical Writing" `
  --technical-owner "Platform Engineering"
```

The source map is a control document, not proof of product behaviour. Replace
its validation placeholders with approved Engineering and QA evidence before
providing it to the model.

## Validate the draft

```powershell
python scripts/validate_ai_user_guide.py ai-authoring/drafts --mode draft
```

After human approval and relocation to `docs/`, validate the published topic:

```powershell
python scripts/validate_ai_user_guide.py docs --mode published
npm run lint-docs
npm run lint:openapi
mkdocs build --strict
```

See `governance/ai-usage-policy.md` and
`governance/user-guide-review-checklist.md` before publication.
