"""The same assertions run against the JSON backend and the SQL backend (SQLite file).
If a test passes for one and fails for the other, that backend deviates from the contract."""
import copy

import pytest
from conftest import job
from storage import Conflict, NotFound
from workshop_sim import run_simulation, seed, validate_scenario


def test_defaults_are_seeded_in_order(backend_store):
    s = backend_store
    s.ensure_seeded()
    s.ensure_seeded()  # idempotent
    assert s.get_tools() == seed.default_tools()
    assert list(s.get_assemblies()) == list(seed.default_assemblies())
    assert s.get_assemblies() == seed.default_assemblies()
    cfg = s.get_config()
    assert cfg["activities"] == seed.default_config()["activities"]
    assert "pressure_test" in cfg["mandatory_activities"]
    assert s.get_jobs() == []


def test_loaded_scenario_is_valid_and_simulates_like_the_seed(backend_store, scenario):
    s = backend_store
    s.upsert_job(seed.SAMPLE_JOB)
    stored = s.load_scenario()
    assert validate_scenario(stored) == []
    expected = run_simulation(scenario([seed.SAMPLE_JOB]))
    actual = run_simulation(stored)
    assert actual["overall_workshop_completion"] == expected["overall_workshop_completion"]
    assert actual["activity_history"] == expected["activity_history"]


def test_config_round_trip(backend_store):
    s = backend_store
    cfg = s.get_config()
    cfg["resources"]["make_up_stands"]["capacity"] = 6
    cfg["calendar"]["non_working_dates"] = ["2026-12-25"]
    s.save_config(cfg)
    again = s.get_config()
    assert again["resources"]["make_up_stands"]["capacity"] == 6 and again["calendar"]["non_working_dates"] == ["2026-12-25"]


def test_tool_insert_update_delete(backend_store):
    s = backend_store
    s.ensure_seeded()
    new = {"id": "landing_nipple", "name": "Landing nipple", "inspection_group": "1",
           "additional_check": {"name": "Gauge check", "minutes": 7}}
    s.upsert_tool(new)
    assert s.get_tools()[-1] == new                       # appended at the end
    updated = dict(new, name="Landing nipple (new)", additional_check=None)
    s.upsert_tool(updated)
    tools = s.get_tools()
    assert tools[-1] == updated and len(tools) == len(seed.default_tools()) + 1  # updated in place, no duplicate
    s.delete_tool("landing_nipple")
    assert s.get_tools() == seed.default_tools()
    with pytest.raises(NotFound):
        s.delete_tool("landing_nipple")


def test_tool_used_by_an_assembly_cannot_be_deleted(backend_store):
    s = backend_store
    s.ensure_seeded()
    with pytest.raises(Conflict):
        s.delete_tool("nipple")
    assert any(t["id"] == "nipple" for t in s.get_tools())


def test_custom_assembly_lifecycle(backend_store):
    s = backend_store
    s.ensure_seeded()
    custom = copy.deepcopy(seed.default_assemblies()["glm_assembly"])
    custom.update(id="special_glm", name="Special GLM", standard=False, assumptions=[])
    custom["route"].insert(custom["route"].index("final_verification"),
                           {"type": "external", "name": "Plug test", "turnaround_minutes": 600})
    s.upsert_assembly(custom)
    assert list(s.get_assemblies())[-1] == "special_glm" and s.get_assemblies()["special_glm"] == custom
    custom["components"] = [{"tool_id": "pup_joint", "quantity": 3}, {"tool_id": "gas_lift_mandrel", "quantity": 1}]
    custom["groups"]["pressure_test"] = "2"
    s.upsert_assembly(custom)                              # replaces components and route steps
    assert s.get_assemblies()["special_glm"] == custom
    s.delete_assembly("special_glm")
    assert "special_glm" not in s.get_assemblies()
    with pytest.raises(NotFound):
        s.delete_assembly("special_glm")


def test_assembly_used_by_a_job_cannot_be_deleted(backend_store):
    s = backend_store
    s.ensure_seeded()
    s.upsert_job({"job_id": "J", "well_name": "W", "assemblies": [{"template_id": "glm_assembly", "quantity": 1}]})
    with pytest.raises(Conflict):
        s.delete_assembly("glm_assembly")
    assert "glm_assembly" in s.get_assemblies()


def test_job_lifecycle_with_item_arrivals(backend_store):
    s = backend_store
    s.ensure_seeded()
    original = {"job_id": "J1", "well_name": "W1", "load_out_date": "2026-12-10", "handover_date": "2026-12-08",
                "assemblies": [{"template_id": "glm_assembly", "quantity": 2, "material_arrival": "2026-11-26T10:00",
                                "force_pressure_failures": 1, "component_arrivals": {"pup_joint#2": "2026-11-26T10:00"}},
                               {"template_id": "nipple_assembly", "quantity": 1}]}
    other = {"job_id": "J2", "well_name": "W2", "assemblies": [{"template_id": "glm_assembly", "quantity": 1}]}
    s.upsert_job(original)
    s.upsert_job(other)
    jobs = {j["job_id"]: j for j in s.get_jobs()}
    assert jobs["J1"] == dict(original) and [j["job_id"] for j in s.get_jobs()] == ["J1", "J2"]
    edited = dict(original, well_name="W1b", assemblies=[{"template_id": "nipple_assembly", "quantity": 4}])
    s.upsert_job(edited)                                   # lines and arrivals are replaced
    assert {j["job_id"]: j for j in s.get_jobs()}["J1"]["assemblies"] == [{"template_id": "nipple_assembly", "quantity": 4}]
    assert [j["job_id"] for j in s.get_jobs()] == ["J1", "J2"]  # order kept
    s.delete_job("J1")
    assert [j["job_id"] for j in s.get_jobs()] == ["J2"]
    with pytest.raises(NotFound):
        s.delete_job("J1")


def test_job_with_unknown_assembly_is_refused(backend_store):
    s = backend_store
    s.ensure_seeded()
    if backend_store.backend_name == "json":
        pytest.skip("the JSON backend relies on the API's validation for references")
    with pytest.raises(Conflict):
        s.upsert_job({"job_id": "X", "well_name": "W", "assemblies": [{"template_id": "ghost", "quantity": 1}]})
    assert s.get_jobs() == []                              # nothing half-saved


def test_runs_are_saved_listed_newest_first_and_fetched(backend_store, scenario):
    s = backend_store
    base = run_simulation(scenario([job("J", ("nipple_assembly", 1))]))
    for run_id, created in (("20261126T090000-aaaaaa", "2026-11-26T09:00:00+00:00"),
                            ("20261126T100000-bbbbbb", "2026-11-26T10:00:00+00:00")):
        s.save_run(dict(base, run_id=run_id, created_at=created))
    listing = s.list_runs()
    assert [r["run_id"] for r in listing] == ["20261126T100000-bbbbbb", "20261126T090000-aaaaaa"]
    assert listing[0]["job_count"] == 1 and listing[0]["all_jobs_ready"] is True
    assert listing[0]["overall_workshop_completion"] == base["overall_workshop_completion"]
    fetched = s.get_run("20261126T090000-aaaaaa")
    assert fetched["activity_history"] == base["activity_history"] and fetched["configuration_snapshot"]
    with pytest.raises(NotFound):
        s.get_run("nope")


def test_unresolved_run_is_stored_faithfully(backend_store, scenario):
    s = backend_store
    bad = {"template_id": "nipple_assembly", "quantity": 1, "force_pressure_failures": 99}
    result = run_simulation(scenario([job("J", (bad, 1))]))
    s.save_run(dict(result, run_id="R-unresolved", created_at="2026-11-26T09:00:00+00:00"))
    summary = s.list_runs()[0]
    assert summary["all_jobs_ready"] is False and summary["overall_workshop_completion"] is None
    assert s.get_run("R-unresolved")["unresolved_assemblies"][0]["assembly"] == "Nipple assembly"


def test_value_too_long_for_the_database_is_a_clear_error(backend_store):
    """Validation normally stops this first; this checks the storage layer's own safety net."""
    from storage import InvalidData
    if backend_store.backend_name == "json":
        pytest.skip("only a database enforces column lengths")
    with pytest.raises(InvalidData):
        backend_store.upsert_tool({"id": "t" * 300, "name": "X", "inspection_group": "1", "additional_check": None})
