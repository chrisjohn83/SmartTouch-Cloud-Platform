"""Jira Cloud REST v3 helpers: comment, guarded transition, create.

Configured by JIRA_BASE_URL, JIRA_EMAIL and JIRA_API_TOKEN (the release-notes workflow
already uses the last two). When Jira is not configured, calls print what they would do
and return without failing, so the pilot can run before Jira is wired up.
"""
from __future__ import annotations

import base64
import json
import os
import urllib.request

import yaml

from .common import PACKAGE_DIR


class JiraError(RuntimeError):
    pass


def load_states() -> dict:
    return yaml.safe_load((PACKAGE_DIR / "states.yaml").read_text(encoding="utf-8"))


def stage_for_status(status_name: str, states: dict) -> str | None:
    for stage, name in states["jira_status"].items():
        if name.lower() == status_name.lower():
            return stage
    return None


def check_transition(current: str, target: str, states: dict) -> None:
    """Raise unless `target` is the next stage after `current` and `current` is not a human gate."""
    stage = states["stages"].get(current)
    if stage is None:
        raise JiraError(f"unknown stage {current!r}")
    if current in states["human_gates"]:
        raise JiraError(f"leaving {current!r} is a human decision; docflow will not do it")
    if stage["next"] != target:
        raise JiraError(f"{current!r} can only move to {stage['next']!r}, not {target!r}")


class Jira:
    def __init__(self):
        self.base = os.environ.get("JIRA_BASE_URL", "").rstrip("/")
        email, token = os.environ.get("JIRA_EMAIL"), os.environ.get("JIRA_API_TOKEN")
        self.enabled = bool(self.base and email and token)
        self.auth = base64.b64encode(f"{email}:{token}".encode()).decode() if self.enabled else ""

    def _call(self, method: str, route: str, payload: dict | None = None) -> dict:
        request = urllib.request.Request(
            f"{self.base}/rest/api/3{route}",
            data=json.dumps(payload).encode() if payload is not None else None,
            method=method,
            headers={"Authorization": f"Basic {self.auth}", "Accept": "application/json",
                     "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read().decode()
                return json.loads(body) if body else {}
        except Exception as error:
            raise JiraError(f"{method} {route} failed: {error}") from error

    @staticmethod
    def _adf(text: str) -> dict:
        paragraphs = [p for p in text.split("\n\n") if p.strip()]
        return {"type": "doc", "version": 1, "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": p}]} for p in paragraphs
        ]}

    def comment(self, key: str, text: str) -> None:
        if not self.enabled:
            print(f"[jira disabled] would comment on {key}:\n{text}")
            return
        self._call("POST", f"/issue/{key}/comment", {"body": self._adf(text)})

    def transition(self, key: str, target: str) -> str:
        states = load_states()
        if not self.enabled:
            print(f"[jira disabled] would move {key} to {target}")
            return "skipped"
        status = self._call("GET", f"/issue/{key}?fields=status")["fields"]["status"]["name"]
        current = stage_for_status(status, states)
        if current is None:
            raise JiraError(f"{key} is in {status!r}, which is not mapped in states.yaml")
        if current == target:
            return "already there"
        check_transition(current, target, states)
        wanted = states["jira_status"][target].lower()
        options = self._call("GET", f"/issue/{key}/transitions")["transitions"]
        match = next((t for t in options if t["to"]["name"].lower() == wanted), None)
        if match is None:
            raise JiraError(f"no Jira transition from {status!r} to {states['jira_status'][target]!r}")
        self._call("POST", f"/issue/{key}/transitions", {"transition": {"id": match["id"]}})
        return "moved"

    def create(self, project: str, summary: str, description: str, issue_type: str = "Task", labels=None) -> str:
        if not self.enabled:
            print(f"[jira disabled] would create in {project}: {summary}")
            return ""
        fields = {"project": {"key": project}, "summary": summary[:250],
                  "description": self._adf(description), "issuetype": {"name": issue_type}}
        if labels:
            fields["labels"] = labels
        return self._call("POST", "/issue", {"fields": fields}).get("key", "")
