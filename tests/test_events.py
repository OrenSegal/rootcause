"""The event log refuses a database written under a different schema, instead of
failing later on the first insert."""

import sqlite3

import pytest

from rootcause.adapters.sqlite_events import SCHEMA_VERSION, SqliteEventLog


def test_new_database_is_stamped_with_the_schema_version(tmp_path):
    path = tmp_path / "runs.sqlite"
    SqliteEventLog(path)
    (version,) = sqlite3.connect(path).execute("pragma user_version").fetchone()
    assert version == SCHEMA_VERSION


def test_a_database_from_another_schema_is_rejected_clearly(tmp_path):
    path = tmp_path / "runs.sqlite"
    old = sqlite3.connect(path)
    old.execute("create table runs (run_id text primary key, scenario_id text, provider text)")
    old.commit()
    with pytest.raises(RuntimeError, match="schema version 0, expected"):
        SqliteEventLog(path)


def test_reopening_a_current_database_keeps_its_runs(tmp_path):
    path = tmp_path / "runs.sqlite"
    run_id = SqliteEventLog(path).start_run(scenario_id="s", agent="a", provider="p")
    assert SqliteEventLog(path).run_info(run_id).agent == "a"


def test_a_current_file_with_a_bumped_user_version_is_refused_not_migrated(tmp_path):
    """Schema bumps are one-way: a file one version ahead is refused with a message that
    says what to do, and the refusal leaves the file untouched."""
    path = tmp_path / "runs.sqlite"
    SqliteEventLog(path).start_run(scenario_id="s", agent="a", provider="p")
    db = sqlite3.connect(path)
    db.execute(f"pragma user_version = {SCHEMA_VERSION + 1}")
    db.commit()
    db.close()
    with pytest.raises(
        RuntimeError, match=rf"version {SCHEMA_VERSION + 1}, expected {SCHEMA_VERSION}"
    ):
        SqliteEventLog(path)
    (version,) = sqlite3.connect(path).execute("pragma user_version").fetchone()
    assert version == SCHEMA_VERSION + 1  # not downgraded by the failed open


def test_the_refusal_names_the_file_and_the_way_out(tmp_path):
    path = tmp_path / "old.sqlite"
    db = sqlite3.connect(path)
    db.execute("create table runs (run_id text)")
    db.execute("pragma user_version = 1")
    db.commit()
    db.close()
    with pytest.raises(RuntimeError) as err:
        SqliteEventLog(path)
    assert str(path) in str(err.value) and "--runlog" in str(err.value)
