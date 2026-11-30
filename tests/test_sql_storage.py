"""Checks that only make sense for the SQL backend (run on a temporary SQLite file)."""
import json

import pytest
from conftest import make_store
from workshop_sim import run_simulation, seed


def _count(store, table):
    from sqlalchemy import text
    with store.Session() as s:
        return s.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()


def test_deleting_a_job_leaves_no_orphan_rows(tmp_path):
    store = make_store("sql", tmp_path)
    store.ensure_seeded()
    store.upsert_job({"job_id": "J", "well_name": "W", "assemblies": [
        {"template_id": "glm_assembly", "quantity": 2, "component_arrivals": {"pup_joint#1": "2026-11-26T10:00"}}]})
    assert _count(store, "job_assemblies") == 1 and _count(store, "job_component_arrivals") == 1
    store.delete_job("J")
    assert _count(store, "job_assemblies") == 0 and _count(store, "job_component_arrivals") == 0


def test_editing_an_assembly_does_not_leave_old_children(tmp_path):
    store = make_store("sql", tmp_path)
    store.ensure_seeded()
    before = (_count(store, "assembly_components"), _count(store, "assembly_route_steps"))
    glm = store.get_assemblies()["glm_assembly"]
    store.upsert_assembly(glm)
    store.upsert_assembly(glm)
    assert (_count(store, "assembly_components"), _count(store, "assembly_route_steps")) == before


def test_seeding_twice_does_not_duplicate(tmp_path):
    store = make_store("sql", tmp_path)
    store.ensure_seeded()
    store._seeded = False
    store.ensure_seeded()
    assert _count(store, "tools") == len(seed.default_tools()) and _count(store, "workshop_config") == 1


def test_run_children_are_written_and_cascade(tmp_path, scenario):
    from conftest import job
    store = make_store("sql", tmp_path)
    result = run_simulation(scenario([job("J", ("glm_assembly", 2))]))
    store.save_run(dict(result, run_id="R", created_at="2026-11-26T09:00:00+00:00"))
    assert _count(store, "simulation_job_results") == 1 and _count(store, "simulation_assembly_results") == 2
    from sqlalchemy import text
    with store.Session.begin() as s:
        s.execute(text("DELETE FROM simulation_runs WHERE run_id = 'R'"))
    assert _count(store, "simulation_job_results") == 0 and _count(store, "simulation_assembly_results") == 0


def test_import_from_json_files_reproduces_the_data(tmp_path):
    from database.seed_database import import_json
    json_store = make_store("json", tmp_path / "old")
    json_store.ensure_seeded()
    json_store.upsert_job(seed.SAMPLE_JOB)
    custom = dict(seed.default_assemblies()["glm_assembly"], id="my_glm", name="My GLM", standard=False, assumptions=[])
    json_store.upsert_assembly(custom)
    result = run_simulation(json_store.load_scenario())
    json_store.save_run(dict(result, run_id="OLD-RUN", created_at="2026-11-20T08:00:00+00:00"))

    sql_store = make_store("sql", tmp_path / "new")
    counts = import_json(sql_store, tmp_path / "old" / "data", tmp_path / "old" / "runs")
    assert counts["runs"] == 1 and counts["jobs"] == 1
    assert sql_store.load_scenario() == json_store.load_scenario()
    assert sql_store.get_run("OLD-RUN")["activity_history"] == result["activity_history"]
    assert import_json(sql_store, tmp_path / "old" / "data", tmp_path / "old" / "runs")["runs"] == 0  # safe to repeat
