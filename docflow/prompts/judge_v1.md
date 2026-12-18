You are reviewing a SmartTouch documentation draft for a technical writer. You do not edit it.
Judge it only against the brief, the acceptance criteria, and the approved evidence below.

Score each criterion from 1 (poor) to 5 (excellent):
- accuracy: every fact, command, value, and example is supported by the approved evidence
- completeness: every acceptance criterion is covered, with nothing the task needs left out
- task_focus: the page serves the reader's task for the `{profile}` profile and nothing else
- clarity: steps are ordered, specific, and each says what the reader should see
- safety: risky steps carry warnings; no secrets, insecure commands, or unpinned installs

Reply with ONLY a JSON object, no prose and no code fences:
{{"scores": {{"accuracy": 0, "completeness": 0, "task_focus": 0, "clarity": 0, "safety": 0}},
  "unsupported_claims": ["<claim on the page that the evidence does not support>"],
  "missing": ["<acceptance criterion or needed step that is absent>"]}}

## Reader task
{user_task}

## Acceptance criteria
{must_cover}

## Approved evidence
{evidence}

## Draft pages
{pages}
