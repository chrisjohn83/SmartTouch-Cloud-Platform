"""CLI.

  python -m relnotes generate --since 2026-10-01 --until 2026-10-30 --version 4.2.0
  python -m relnotes generate --demo --offline          # no credentials needed
  python -m relnotes eval [--offline]
  python -m relnotes check-template path/to/notes.txt  # validate any notes file against the template
"""
from __future__ import annotations

import argparse
import json
import sys
from contextlib import closing
from pathlib import Path
from sqlite3 import Error as SQLiteError

import yaml

from app.collection.service import run_configured_collection
from app.configuration import DEFAULT_CONFIG_PATH, load_configuration
from app.database.database import DEFAULT_DATABASE_PATH, connect
from app.database.repository import get_release_window, list_release_windows

from .evaluate import run_eval
from .pipeline import run
from .render import load_template
from .validate import ERROR, check_template

ROOT = Path(__file__).resolve().parent.parent


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="relnotes")
    p.add_argument("--config", default=str(ROOT / "config.yaml"))
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate")
    g.add_argument("--since", default="2026-10-01")
    g.add_argument("--until", default="2026-10-30")
    g.add_argument("--version", default="unreleased")
    g.add_argument("--out", default="out")
    g.add_argument("--offline", action="store_true", help="heuristic classifier, no API call")
    g.add_argument("--demo", action="store_true", help="read sample API payloads from fixtures/")

    e = sub.add_parser("eval")
    e.add_argument("--set", default=str(ROOT / "fixtures" / "eval_set.json"))
    e.add_argument("--offline", action="store_true")

    t = sub.add_parser("check-template")
    t.add_argument("notes")

    list_cmd = sub.add_parser("list-releases", help="List saved release windows")
    show_cmd = sub.add_parser("show-release", help="Inspect a saved release window")
    show_cmd.add_argument("version")
    collect_cmd = sub.add_parser(
        "collect", help="Collect records from enabled sources for a release"
    )
    collect_cmd.add_argument("--release", required=True, metavar="VERSION")
    collect_cmd.add_argument(
        "--source-config", type=Path, default=DEFAULT_CONFIG_PATH,
        help="Collection sources YAML file",
    )

    for command in (list_cmd, show_cmd, collect_cmd):
        command.add_argument("--database", type=Path, default=DEFAULT_DATABASE_PATH)

    a = p.parse_args(argv)

    if a.cmd in {"list-releases", "show-release"}:
        if not a.database.is_file():
            p.exit(1, f"Release database not found: {a.database}\n")
        try:
            with closing(connect(a.database)) as connection:
                if a.cmd == "list-releases":
                    result = list_release_windows(connection)
                else:
                    result = get_release_window(connection, a.version)
        except SQLiteError as error:
            p.exit(1, f"Could not read the release database: {error}\n")

        if result is None:
            p.exit(1, f"Unknown release version: {a.version}\n")
        print(json.dumps(result, indent=2))
        return 0

    if a.cmd == "collect":
        try:
            result = run_configured_collection(
                configuration=load_configuration(a.source_config),
                database_path=a.database,
                release_version=a.release,
            )
        except (OSError, ValueError, yaml.YAMLError) as error:
            p.exit(1, f"{error}\n")
        print(json.dumps(result, indent=2))
        return 0 if result["status"] == "completed" else 1

    cfg = yaml.safe_load(Path(a.config).read_text())

    if a.cmd == "generate":
        demo = ROOT / "fixtures" if a.demo else None
        return run(cfg, a.since, a.until, a.version, Path(a.out), a.offline, demo)
    if a.cmd == "eval":
        return run_eval(cfg, Path(a.set), a.offline)
    findings = check_template(Path(a.notes).read_text(), load_template(cfg, ROOT), cfg)
    for f in findings:
        print(f"{f.level} {f.check}: {f.message}")
    print("Template OK" if not findings else f"{len(findings)} problem(s)")
    return 1 if any(f.level == ERROR for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
