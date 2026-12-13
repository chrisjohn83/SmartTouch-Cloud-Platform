"""Style guides: Microsoft for guides, Google for API docs; CI checks in the governance model."""
from pathlib import Path

from docflow import evals, governance, style

ROOT = Path(__file__).resolve().parents[2]


def rules(text, guide):
    return {f.rule for f in style.check_text(text, guide)[0]}


def test_guide_follows_profile_then_folder_then_front_matter():
    assert style.guide_for("user-guide") == style.guide_for("installation") == style.guide_for("configuration") == "microsoft"
    assert style.guide_for("api-reference") == style.guide_for("api-how-to") == "google"
    assert style.guide_for(None, "docs/api-reference/device-api.md") == "google"
    assert style.guide_for(None, "docs/developers/x.md") == "microsoft"
    assert style.guide_for("user-guide", front_matter={"style-guide": "google"}) == "google"


def test_same_text_is_judged_by_each_guide():
    text = "Click the Save button."
    assert "MS-SELECT" in rules(text, "microsoft")      # Microsoft: use "select"
    assert "GG-CLICK-ON" not in rules(text, "google")   # Google: "click" is fine, only "click on" is not
    assert "GG-CLICK-ON" in rules("Click on Save.", "google")


def test_replacements_and_links_are_in_the_message():
    finding = next(f for f in style.check_text("Utilize the CLI.", "microsoft")[0] if f.rule == "MS-SIMPLE-WORDS")
    assert "→ “use”" in finding.message and "learn.microsoft.com/en-us/style-guide" in finding.message


def test_eval_style_scores_changed_lines_only():
    brief = {"profile": "user-guide"}
    old = "We will keep this.\n"
    result = evals.eval_style(brief, {"docs/a.md": old + "Select **Save**.\n"}, {"docs/a.md": old})
    assert result.score == 1.0 and not result.findings and "Microsoft" in result.note
    result = evals.eval_style(brief, {"docs/a.md": old + "We will save it.\n"}, {"docs/a.md": old})
    assert result.score < 1.0 and {"MS-WE", "MS-WILL"} <= {f.rule for f in result.findings}


def test_drafting_prompt_carries_the_style_guide():
    text = style.drafting_guidance("google")
    assert "Google developer documentation style guide" in text and "code font" in text


def test_every_rule_links_to_its_guide():
    for name, guide in style.guides().items():
        host = "learn.microsoft.com" if name == "microsoft" else "developers.google.com"
        for rule in style.rules_for(name):
            assert host in rule["link"], rule["id"]


def test_ci_checks_are_read_from_the_workflows():
    ci = governance.ci_checks(ROOT)
    steps = {(c["file"], c["step"]): c for c in ci["checks"]}
    assert ci["workflows"] >= 10
    assert steps[("docs-gate.yml", "Guardrails on lines added by this PR")]["effect"] == "required"
    assert steps[("docs-gate.yml", "Run evals")]["effect"] == "advisory"
    vale = next(c for c in ci["checks"] if c["category"] == "Style guide")
    assert vale["effect"] == "advisory"
    assert not any(c["step"].startswith("Install") for c in ci["checks"])
    assert any(c["file"] == "openapi-breaking-changes.yml" and c["effect"] == "required" for c in ci["checks"])
