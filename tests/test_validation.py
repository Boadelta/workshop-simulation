from conftest import job
from workshop_sim import validate_scenario, run_simulation


def test_seed_data_is_valid(scenario):
    assert validate_scenario(scenario([job("J", ("nipple_assembly", 1))])) == []


def test_missing_group_for_assembly_level_step(scenario):
    sc = scenario([job("J", ("glm_assembly", 1))])
    del sc["assemblies"]["glm_assembly"]["groups"]["torquing"]
    assert any("group for Torquing" in e for e in validate_scenario(sc))


def test_unknown_tool_and_bad_inspection_group(scenario):
    sc = scenario([])
    sc["tools"][0]["inspection_group"] = "9"
    sc["assemblies"]["glm_assembly"]["components"][0]["tool_id"] = "nope"
    errs = validate_scenario(sc, require_jobs=False)
    assert any("inspection group" in e for e in errs) and any("unknown tool" in e for e in errs)


def test_item_step_after_assembly_step_rejected(scenario):
    sc = scenario([])
    sc["assemblies"]["glm_assembly"]["route"] = ["make_up", "technical_inspection"]
    assert any("must come before" in e for e in validate_scenario(sc, require_jobs=False))


def test_resource_need_cannot_exceed_capacity(scenario):
    sc = scenario([])
    sc["config"]["activities"]["final_verification"]["resources"]["inspection_pool"] = 9
    assert any("only 4 exist" in e for e in validate_scenario(sc, require_jobs=False))


def test_unknown_assembly_in_job_and_empty_jobs(scenario):
    assert any("unknown assembly" in e for e in validate_scenario(scenario([job("J", ("ghost", 1))])))
    assert any("at least one job" in e for e in validate_scenario(scenario([])))


def test_run_refuses_invalid_scenario(scenario):
    import pytest
    with pytest.raises(ValueError):
        run_simulation(scenario([job("J", ("ghost", 1))]))


def test_additional_checks_must_follow_inspection(scenario):
    sc = scenario([])
    sc["assemblies"]["glm_assembly"]["route"] = ["additional_quality_checks", "technical_inspection", "make_up"]
    assert any("before Additional Quality Checks" in e for e in validate_scenario(sc, require_jobs=False))
    sc["assemblies"]["glm_assembly"]["route"] = ["additional_quality_checks", "make_up"]
    assert any("need Technical Inspection" in e for e in validate_scenario(sc, require_jobs=False))


def test_duplicate_route_steps_rejected(scenario):
    sc = scenario([])
    sc["assemblies"]["glm_assembly"]["route"] = ["technical_inspection", "make_up", "make_up"]
    assert any("repeats Make-up" in e for e in validate_scenario(sc, require_jobs=False))


def test_arrival_keys_must_belong_to_the_assembly(scenario):
    line = {"template_id": "nipple_assembly", "quantity": 1, "component_arrivals": {"pup_joint#3": "2026-11-26T10:00", "ghost": "2026-11-26"}}
    errs = validate_scenario(scenario([job("J", (line, 1))]))
    assert sum("arrival key" in e for e in errs) == 2


def test_malformed_data_gives_messages_not_exceptions(scenario):
    for mutate in (
        lambda s: s["config"]["resources"]["inspection_pool"].pop("capacity"),
        lambda s: s["config"]["resources"]["inspection_pool"].update(capacity="lots"),
        lambda s: s["config"]["activities"]["make_up"]["groups"].update({"1": "fast"}),
        lambda s: s["config"].pop("calendar"),
        lambda s: s["config"]["pressure_test_failure"].update(probability="high"),
        lambda s: s["assemblies"]["glm_assembly"].pop("components"),
        lambda s: s["tools"][0].pop("id"),
    ):
        sc = scenario([job("J", ("glm_assembly", 1))])
        mutate(sc)
        errs = validate_scenario(sc)   # must not raise
        assert errs and all(isinstance(e, str) for e in errs)


def test_mandatory_activities_cannot_be_left_out(scenario):
    sc = scenario([])
    sc["assemblies"]["glm_assembly"]["route"] = ["technical_inspection", "make_up"]
    sc["assemblies"]["glm_assembly"]["groups"] = {"make_up": "1"}
    errs = validate_scenario(sc, require_jobs=False)
    assert any("Pressure Test is required" in e for e in errs) and any("Final Verification is required" in e for e in errs)


def test_optional_activities_may_still_be_skipped(scenario):
    # torquing (and additional checks) are not mandatory: Seal unit + SAGS legitimately has no torque step
    assert validate_scenario(scenario([job("J", ("seal_unit_sags", 1))])) == []


def test_mandatory_list_is_configurable(scenario):
    sc = scenario([])
    sc["config"]["mandatory_activities"] = ["make_up"]
    sc["assemblies"]["glm_assembly"]["route"] = ["make_up"]
    sc["assemblies"]["glm_assembly"]["groups"] = {"make_up": "1"}
    assert validate_scenario(sc, require_jobs=False) == []
    sc["config"]["mandatory_activities"] = ["nonexistent"]
    assert any("unknown activity" in e for e in validate_scenario(sc, require_jobs=False))


def test_text_longer_than_the_database_columns_is_refused(scenario):
    from workshop_sim.validation import MAX_ID, MAX_NAME
    def refused(mutate, **kw):
        sc = scenario([job("J", ("glm_assembly", 1))])
        mutate(sc)
        return any("too long" in e for e in validate_scenario(sc, **kw))
    assert refused(lambda s: s["tools"][1].update(name="x" * (MAX_NAME + 1)))
    assert refused(lambda s: s["assemblies"]["glm_assembly"].update(name="x" * (MAX_NAME + 1)))
    assert refused(lambda s: s["jobs"][0].update(well_name="x" * (MAX_NAME + 1)))
    assert refused(lambda s: s["jobs"][0].update(job_id="J" * (MAX_ID + 1)))
    assert refused(lambda s: s["assemblies"]["glm_assembly"]["route"].insert(
        5, {"type": "external", "name": "x" * (MAX_NAME + 1), "turnaround_minutes": 60}))
    assert refused(lambda s: s["config"]["activities"]["make_up"]["groups"].update({"g" * 21: 5}))
    assert not refused(lambda s: s["jobs"][0].update(well_name="x" * MAX_NAME))   # exactly at the limit is fine
