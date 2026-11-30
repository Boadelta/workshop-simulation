"""Round-trip tests for the dict <-> table-row mapping (no database needed)."""
import copy

from conftest import job
from database import mapping
from workshop_sim import run_simulation, seed


def test_tools_round_trip():
    tools = seed.default_tools()
    assert [mapping.row_to_tool(mapping.tool_to_row(t, i)) for i, t in enumerate(tools)] == tools


def test_tool_without_check_has_empty_check_columns():
    row = mapping.tool_to_row({"id": "x", "name": "X", "inspection_group": 2, "additional_check": None}, 1)
    assert row["check_name"] is None and row["inspection_group"] == "2"


def test_every_standard_template_round_trips():
    for tpl in seed.default_assemblies().values():
        parts = mapping.template_to_rows(tpl, 1)
        assert mapping.rows_to_template(*parts) == tpl, tpl["id"]


def test_template_with_outsourced_step_keeps_order_and_groups():
    tpl = copy.deepcopy(seed.default_assemblies()["glm_assembly"])
    tpl["standard"] = False
    tpl["route"].insert(tpl["route"].index("final_verification"),
                        {"type": "external", "name": "Plug test", "turnaround_minutes": 600})
    template, components, steps = mapping.template_to_rows(tpl, 3)
    assert [s["position"] for s in steps] == list(range(len(tpl["route"])))
    assert mapping.rows_to_template(template, components, list(reversed(steps))) == tpl  # order restored from positions


def test_job_with_arrivals_round_trips():
    original = {"job_id": "J", "well_name": "W", "load_out_date": "2026-12-10", "handover_date": None,
                "assemblies": [{"template_id": "glm_assembly", "quantity": 2, "material_arrival": "2026-11-26T10:00",
                                "force_pressure_failures": 1, "component_arrivals": {"pup_joint#2": "2026-11-26T10:00"}},
                               {"template_id": "nipple_assembly", "quantity": 1}]}
    row, lines = mapping.job_to_rows(original, 1)
    rebuilt = mapping.rows_to_job(row, [(line, [dict(a, job_assembly_id=0) for a in arrivals]) for line, arrivals in lines])
    assert rebuilt == original


def test_run_rows_carry_unresolved_status_and_full_result(scenario):
    bad = {"template_id": "nipple_assembly", "quantity": 1, "force_pressure_failures": 99}
    result = run_simulation(scenario([job("J", (bad, 1), ("glm_assembly", 1))]))
    result["run_id"], result["created_at"] = "R1", "2026-11-26T09:00:00+00:00"
    run, jobs, assemblies = mapping.run_to_rows(result)
    assert run["all_jobs_ready"] is False and run["result"] is result and run["engine_version"] == "0.7.1"
    assert jobs[0]["status"] == "not_ready" and jobs[0]["unresolved_assemblies"] == ["Nipple assembly"]
    assert sorted(a["status"] for a in assemblies) == ["ready", "unresolved"]
    summary = mapping.run_row_summary(run)
    assert summary["run_id"] == "R1" and summary["overall_workshop_completion"] is None
