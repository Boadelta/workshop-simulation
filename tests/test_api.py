"""API handler tests, run against both storage backends. Handlers are called directly,
so they need FastAPI and SimPy installed (pip install -r requirements.txt) but no HTTP server."""
import pytest
pytest.importorskip("fastapi")
pytest.importorskip("simpy")
from fastapi import HTTPException

import api
from conftest import make_store
from storage import NotFound
from workshop_sim import seed


@pytest.fixture(params=["json", "sql"])
def api_store(request, tmp_path, monkeypatch):
    store = make_store(request.param, tmp_path)
    monkeypatch.setattr(api, "store", store)
    return store


def status(fn, *args):
    try:
        fn(*args)
    except HTTPException as exc:
        return exc.status_code
    return None


def test_defaults_come_from_register(api_store):
    assert {a["id"] for a in api.get_assemblies()} == set(seed.DEFAULT_ASSEMBLIES)
    union = next(a for a in api.get_assemblies() if a["id"] == "adjustable_union_assembly")
    assert "pressure_test" in union["route"] and union["groups"]["pressure_test"] == "1"
    seal = next(a for a in api.get_assemblies() if a["id"] == "seal_unit_sags")
    assert "torquing" not in seal["route"]
    assert api.storage_info()["backend"] == api_store.backend


def test_job_roundtrip_and_simulation(api_store):
    api.add_job(api.sample_job())
    assert status(api.add_job, api.sample_job()) == 409
    result = api.create_simulation({"start_datetime": "2026-11-26T08:00", "seed": 2})
    assert result["assembly_count"] == 7
    assert api.get_simulation(result["run_id"])["run_id"] == result["run_id"]
    assert api.list_simulations()[0]["run_id"] == result["run_id"]
    assert api.export_history(result["run_id"]).body.startswith("job_id")
    with pytest.raises(NotFound):
        api.get_simulation("nope")


def test_custom_assembly_clone_edit_and_protection(api_store):
    custom = api.clone_assembly("glm_assembly", {"name": "Special GLM"})
    assert custom["standard"] is False
    custom["groups"]["pressure_test"] = "2"
    assert api.update_assembly(custom["id"], custom)["groups"]["pressure_test"] == "2"
    assert api.get_assemblies()[0]["id"] != custom["id"]
    assert status(api.delete_assembly, "glm_assembly") == 409  # standard
    api.add_job({"job_id": "J", "well_name": "W", "assemblies": [{"template_id": custom["id"], "quantity": 1}]})
    assert status(api.delete_assembly, custom["id"]) == 409  # in use


def test_invalid_changes_are_rejected(api_store):
    cfg = api.get_config()
    cfg["activities"]["torquing"]["resources"]["bucking_machines"] = 5
    assert status(api.update_config, cfg) == 400
    assert status(api.delete_tool, "nipple") == 409
    assert status(api.add_job, {"job_id": "X", "well_name": "W", "assemblies": [{"template_id": "ghost"}]}) == 400
    assert api.get_jobs() == []


def test_reset_standard_assembly(api_store):
    union = next(a for a in api.get_assemblies() if a["id"] == "adjustable_union_assembly")
    union["groups"]["pressure_test"] = "2"
    api.update_assembly(union["id"], union)
    assert api.reset_assembly(union["id"])["groups"]["pressure_test"] == "1"


def test_tool_and_job_editing(api_store):
    api.add_tool({"name": "Landing nipple", "inspection_group": 1})
    assert any(t["id"] == "landing_nipple" for t in api.get_tools())
    api.delete_tool("landing_nipple")
    api.add_job({"job_id": "J2", "well_name": "W", "assemblies": [{"template_id": "glm_assembly", "quantity": 1}]})
    api.update_job("J2", {"well_name": "W2", "assemblies": [{"template_id": "glm_assembly", "quantity": 3,
                                                           "component_arrivals": {"pup_joint#1": "2026-11-26T10:00"}}]})
    job = api.get_jobs()[0]
    assert job["well_name"] == "W2" and job["assemblies"][0]["component_arrivals"] == {"pup_joint#1": "2026-11-26T10:00"}
    api.delete_job("J2")
    assert api.get_jobs() == []
    with pytest.raises(NotFound):
        api.delete_job("J2")


def test_unresolved_run_flows_through_the_api(api_store):
    api.add_job({"job_id": "BAD", "well_name": "W", "assemblies": [
        {"template_id": "nipple_assembly", "quantity": 1, "force_pressure_failures": 99}]})
    result = api.create_simulation({})
    assert result["all_jobs_ready"] is False and result["overall_workshop_completion"] is None
    assert api.list_simulations()[0]["all_jobs_ready"] is False
