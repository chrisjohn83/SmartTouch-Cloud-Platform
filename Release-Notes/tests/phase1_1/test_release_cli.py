import json
from contextlib import closing

from app.database.database import connect, initialize_database
from app.database.repository import create_release_window
from relnotes import __main__ as cli


def test_release_cli_lists_and_shows_saved_window(tmp_path, capsys):
    database = tmp_path / "release_notes.db"
    initialize_database(database)
    with closing(connect(database)) as connection:
        create_release_window(
            connection,
            release_version="2026.11",
            name="November release",
            window_start="2026-11-01T00:00:00+00:00",
            window_end="2026-11-20T00:00:00+00:00",
        )

    assert cli.main(["list-releases", "--database", str(database)]) == 0
    releases = json.loads(capsys.readouterr().out)
    assert [release["release_version"] for release in releases] == ["2026.11"]

    assert cli.main(["show-release", "2026.11", "--database", str(database)]) == 0
    release = json.loads(capsys.readouterr().out)
    assert release["name"] == "November release"
    assert release["status"] == "draft"
    assert release["item_count"] == release["run_count"] == 0


def test_release_cli_passes_selected_version_to_collection(tmp_path, capsys, monkeypatch):
    database = tmp_path / "release_notes.db"

    source_config = tmp_path / "sources.yaml"
    configuration = {"sources": {"jira": {"enabled": True}}}

    def fake_load(path):
        assert path == source_config
        return configuration

    def fake_collect(*, configuration, database_path, release_version):
        assert configuration == {"sources": {"jira": {"enabled": True}}}
        assert database_path == database
        assert release_version == "2026.11"
        return {"run_id": 42, "collected": 1, "status": "completed"}

    monkeypatch.setattr(cli, "load_configuration", fake_load)
    monkeypatch.setattr(cli, "run_configured_collection", fake_collect)

    assert cli.main(
        ["collect", "--release", "2026.11", "--database", str(database),
         "--source-config", str(source_config)]
    ) == 0
    assert json.loads(capsys.readouterr().out) == {
        "run_id": 42, "collected": 1, "status": "completed",
    }
