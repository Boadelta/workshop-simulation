import pytest
from conftest import job
from workshop_sim import run_simulation


def hist(r, **match):
    return [h for h in r["activity_history"] if all(h[k] == v for k, v in match.items())]


def test_single_assembly_timeline(scenario):
    # items 3 min in parallel -> make-up 8 -> torque 5 -> pressure 45 (tea pause) -> verify 5
    r = run_simulation(scenario([job("J", ("nipple_assembly", 1))]))
    assert r["jobs"][0]["completion"] == "2026-11-25T09:21"
    pt = hist(r, activity_key="pressure_test")[0]
    assert (pt["start"], pt["finish"]) == ("2026-11-25T08:16", "2026-11-25T09:16")
    assert pt["processing_minutes"] == 45


def test_inspection_is_per_item_with_item_groups(scenario):
    r = run_simulation(scenario([job("J", ("safety_valve_assembly", 1))]))
    ins = hist(r, activity_key="technical_inspection")
    assert len(ins) == 5  # 2 pup joints + 2 flow couplings + safety valve
    assert {h["item"]: h["processing_minutes"] for h in ins}["Safety valve"] == 5
    assert all(h["processing_minutes"] == 3 for h in ins if "joint" in h["item"] or "coupling" in h["item"])


def test_make_up_waits_for_slowest_item_including_function_test(scenario):
    r = run_simulation(scenario([job("J", ("safety_valve_assembly", 1))]))
    mu = hist(r, activity_key="make_up")[0]
    # 5 items but only 4 inspectors: the valve waits 3 min, is inspected 3-8,
    # then function-tested 8-28; make-up joins on that slowest item.
    assert mu["start_minute"] == 28
    assert mu["processing_minutes"] == 15  # group 2


def test_seal_unit_sags_skips_torquing_and_adjustable_union_is_pressure_tested(scenario):
    r = run_simulation(scenario([job("J", ("seal_unit_sags", 1), ("adjustable_union_assembly", 1))]))
    seal = [h for h in r["activity_history"] if h["assembly"] == "Seal unit + SAGS"]
    assert "torquing" not in {h["activity_key"] for h in seal}
    union = [h for h in r["activity_history"] if h["assembly"] == "Adjustable union assembly"]
    assert "pressure_test" in {h["activity_key"] for h in union}
    assert hist(r, assembly="Adjustable union assembly", activity_key="pressure_test")[0]["processing_minutes"] == 45


def test_assembly_group_comes_from_template_not_job(scenario):
    r = run_simulation(scenario([job("J", ("dual_packer_assembly", 1))]))
    assert hist(r, activity_key="make_up")[0]["processing_minutes"] == 25
    assert hist(r, activity_key="torquing")[0]["processing_minutes"] == 15
    assert hist(r, activity_key="final_verification")[0]["processing_minutes"] == 12


def test_no_deadlock_with_shared_pool_and_many_assemblies(scenario):
    r = run_simulation(scenario([job("A", ("safety_valve_assembly", 6), ("glm_assembly", 6)),
                                 job("B", ("dual_packer_assembly", 6), ("nipple_assembly", 6))]))
    assert r["assembly_count"] == 24 and len(r["assemblies"]) == 24


def test_inspection_and_final_verification_share_one_pool(scenario):
    sc = scenario([job("J", ("nipple_assembly", 1))])
    sc["config"]["resources"]["inspection_pool"]["capacity"] = 2  # FV needs both
    r = run_simulation(sc)
    fv = hist(r, activity_key="final_verification")[0]
    assert fv["processing_minutes"] == 5 and r["assembly_count"] == 1


def test_priority_earliest_load_out_first(scenario):
    sc = scenario([job("LATE", ("dual_packer_assembly", 4), load_out_date="2026-12-20"),
                   job("EARLY", ("dual_packer_assembly", 4), load_out_date="2026-12-01")])
    sc["config"]["resources"]["pressure_test_bays"]["capacity"] = 1
    sc["config"]["activities"]["pressure_test"]["resources"] = {"pressure_test_bays": 1}
    r = run_simulation(sc)
    done = {j["job_id"]: j["completion_minute"] for j in r["jobs"]}
    assert done["EARLY"] < done["LATE"]


def test_material_arrival_delays_start(scenario):
    line = {"template_id": "nipple_assembly", "quantity": 1, "material_arrival": "2026-11-26T10:00"}
    r = run_simulation(scenario([job("J", (line, 1))]))
    assert hist(r, activity_key="technical_inspection")[0]["start"] == "2026-11-26T10:00"


def test_forced_pressure_failure_triggers_replacement_and_retest(scenario):
    line = {"template_id": "nipple_assembly", "quantity": 1, "force_pressure_failures": 1}
    base = run_simulation(scenario([job("J", ("nipple_assembly", 1))]))
    r = run_simulation(scenario([job("J", (line, 1))]))
    assert len(hist(r, activity_key="pressure_test")) == 2
    assert r["assemblies"][0]["pressure_test_attempts"] == 2
    assert len(r["events"]) == 1 and "failed" in r["events"][0]["event"]
    assert r["overall_workshop_completion_minute"] > base["overall_workshop_completion_minute"] + 240


def test_failure_probability_is_reproducible_with_seed(scenario):
    sc = scenario([job("J", ("glm_assembly", 8))])
    sc["config"]["pressure_test_failure"]["probability"] = 0.5
    a, b = run_simulation(sc, seed=7), run_simulation(sc, seed=7)
    assert a["events"] == b["events"] and a["events"]


def test_outsourced_service_adds_elapsed_time(scenario):
    sc = scenario([job("J", ("nipple_assembly", 1))])
    route = sc["assemblies"]["nipple_assembly"]["route"]
    route.insert(route.index("final_verification"), {"type": "external", "name": "Nipple plug testing", "turnaround_minutes": 600})
    r = run_simulation(sc)
    ext = hist(r, activity_key="external_service")[0]
    assert ext["processing_minutes"] == 600 and ext["item"] == "Nipple plug testing"


def test_working_time_pauses_overnight(scenario):
    sc = scenario([job("J", ("dual_packer_assembly", 1))])
    sc["config"]["start_datetime"] = "2026-11-25T16:30"
    r = run_simulation(sc)
    assert r["jobs"][0]["completion"].startswith("2026-11-26")


def test_handover_check_and_utilisation(scenario):
    r = run_simulation(scenario([job("J", ("nipple_assembly", 1), handover_date="2026-11-25")]))
    assert r["jobs"][0]["meets_handover"] is True
    late = run_simulation(scenario([job("J", ("nipple_assembly", 1), handover_date="2026-11-20")]))
    assert late["jobs"][0]["meets_handover"] is False and late["jobs"][0]["days_late"] == 5
    assert all(0 <= u["utilisation_pct"] <= 100 for u in r["resource_utilisation"])


def test_outputs_written(scenario, tmp_path):
    run_simulation(scenario([job("J", ("nipple_assembly", 1))]), output_dir=tmp_path)
    assert (tmp_path / "activity_history.csv").read_text().startswith("job_id")


def test_report_carries_load_out_margin(scenario):
    r = run_simulation(scenario([job("J", ("nipple_assembly", 1), handover_date="2026-11-20", load_out_date="2026-11-30")]))
    j = r["jobs"][0]
    assert j["days_late"] == 5 and j["days_before_load_out"] == 5 and j["load_out_date"] == "2026-11-30"
    none = run_simulation(scenario([job("J", ("nipple_assembly", 1))]))["jobs"][0]
    assert none["days_before_load_out"] is None


# ---------------- v0.7: accuracy fixes ----------------

def test_exhausted_retests_leave_assembly_unresolved_and_block_the_job(scenario):
    always_fails = {"template_id": "nipple_assembly", "quantity": 1, "force_pressure_failures": 99}
    r = run_simulation(scenario([job("J", (always_fails, 1), ("glm_assembly", 1), handover_date="2026-12-31")]))
    bad = next(a for a in r["assemblies"] if a["status"] == "unresolved")
    assert bad["ready"] is None and bad["pressure_test_attempts"] == 4  # first test + 3 retests
    assert not [h for h in r["activity_history"] if h["assembly"] == "Nipple assembly" and h["activity_key"] == "final_verification"]
    j = r["jobs"][0]
    assert j["status"] == "not_ready" and j["completion"] is None and j["unresolved_assemblies"] == ["Nipple assembly"]
    assert j["meets_handover"] is False and j["days_late"] is None
    assert r["all_jobs_ready"] is False and r["overall_workshop_completion"] is None
    assert len(r["unresolved_assemblies"]) == 1 and any("UNRESOLVED" in e["event"] for e in r["events"])
    ok = next(a for a in r["assemblies"] if a["status"] == "ready")  # the healthy assembly still finishes
    assert ok["ready"] is not None


def test_ready_jobs_still_report_when_another_job_is_unresolved(scenario):
    bad = {"template_id": "nipple_assembly", "quantity": 1, "force_pressure_failures": 99}
    r = run_simulation(scenario([job("BAD", (bad, 1)), job("GOOD", ("glm_assembly", 1))]))
    by = {j["job_id"]: j for j in r["jobs"]}
    assert by["GOOD"]["status"] == "ready" and by["BAD"]["status"] == "not_ready"
    # no overall completion while any job is unresolved; the last ready job is reported separately
    assert r["all_jobs_ready"] is False and r["overall_workshop_completion"] is None
    assert r["overall_workshop_completion_minute"] is None
    assert r["last_ready_job_completion"] == by["GOOD"]["completion"]


def test_priority_applies_from_the_first_request(scenario):
    # the later load-out job is listed first and both want the same scarce inspectors at t=0
    sc = scenario([job("LATE", ("nipple_assembly", 1), load_out_date="2026-12-20"),
                   job("EARLY", ("nipple_assembly", 1), load_out_date="2026-12-01")])
    sc["config"]["resources"]["inspection_pool"]["capacity"] = 3
    first = min((h for h in run_simulation(sc)["activity_history"] if h["activity_key"] == "technical_inspection"),
                key=lambda h: (h["start_minute"], h["job_id"] != "EARLY"))
    assert first["job_id"] == "EARLY"
    r = run_simulation(sc)
    started_at_zero = {h["job_id"] for h in r["activity_history"] if h["activity_key"] == "technical_inspection" and h["start_minute"] == 0}
    assert started_at_zero == {"EARLY"}  # 3 inspectors, EARLY has 3 items: LATE must wait


def test_larger_urgent_request_is_not_starved_by_smaller_lower_priority_tasks(scenario):
    urgent = {"template_id": "nipple_assembly", "quantity": 1, "material_arrival": "2026-11-25T08:10"}
    sc = scenario([job("URGENT", (urgent, 1), load_out_date="2026-12-01"),
                   job("BULK", ("nipple_assembly", 40), load_out_date="2026-12-30")])
    sc["config"]["resources"]["inspection_pool"]["capacity"] = 2
    r = run_simulation(sc)
    fv = next(h for h in r["activity_history"] if h["job_id"] == "URGENT" and h["activity_key"] == "final_verification")
    overtaking = [h for h in r["activity_history"] if h["job_id"] == "BULK" and h["activity_key"] == "technical_inspection"
                  and fv["requested_minute"] < h["start_minute"] < fv["start_minute"]]
    assert overtaking == []
    assert fv["queue_wait_minutes"] < 10  # was ~110 min (71 lower-priority inspections overtook it) before v0.7


def test_resources_are_not_held_while_the_workshop_is_closed(scenario):
    # LOW is ready for its only step at exactly 17:00, HIGH at 07:00 next morning (before opening).
    # With one stand, HIGH (earlier load-out) must get it at 08:00; old behaviour let LOW hold it overnight.
    sc = scenario([])
    sc["assemblies"]["mu_only"] = {"id": "mu_only", "name": "Make-up only", "standard": False, "components": [],
                                   "route": ["make_up"], "groups": {"make_up": "1"}, "assumptions": []}
    sc["config"]["resources"]["make_up_stands"]["capacity"] = 1
    sc["config"]["mandatory_activities"] = []  # this test uses a make-up-only route
    sc["config"]["start_datetime"] = "2026-11-25T16:00"
    low = {"template_id": "mu_only", "quantity": 1, "material_arrival": "2026-11-25T17:00"}
    high = {"template_id": "mu_only", "quantity": 1, "material_arrival": "2026-11-26T07:00"}
    sc["jobs"] = [job("LOW", (low, 1), load_out_date="2026-12-30"), job("HIGH", (high, 1), load_out_date="2026-12-01")]
    r = run_simulation(sc)
    start = {h["job_id"]: h["start"] for h in r["activity_history"] if h["activity_key"] == "make_up"}
    assert start["HIGH"] == "2026-11-26T08:00" and start["LOW"] > start["HIGH"]


def test_waiting_for_working_hours_is_not_counted_as_resource_queueing(scenario):
    sc = scenario([job("J", ("nipple_assembly", 1))])
    sc["config"]["start_datetime"] = "2026-11-25T17:30"  # workshop closed
    r = run_simulation(sc)
    first = r["activity_history"][0]
    assert first["start"] == "2026-11-26T08:00"
    assert first["calendar_wait_minutes"] > 0 and first["queue_wait_minutes"] == 0


def test_each_item_can_have_its_own_arrival(scenario):
    line = {"template_id": "nipple_assembly", "quantity": 1, "component_arrivals": {"pup_joint#2": "2026-11-26T10:00"}}
    r = run_simulation(scenario([job("J", (line, 1))]))
    ins = {h["item"]: h for h in r["activity_history"] if h["activity_key"] == "technical_inspection"}
    assert ins["Pup joint 1/2"]["start"] == "2026-11-25T08:00"
    assert ins["Pup joint 2/2"]["start"] == "2026-11-26T10:00"
    assert hist(r, activity_key="make_up")[0]["start"] == "2026-11-26T10:03"
    all_units = {"template_id": "nipple_assembly", "quantity": 1, "component_arrivals": {"pup_joint": "2026-11-26T10:00"}}
    r2 = run_simulation(scenario([job("J", (all_units, 1))]))
    assert all(h["start"] == "2026-11-26T10:00" for h in r2["activity_history"] if h["item"].startswith("Pup joint"))


# ---------------- v0.7.1 ----------------
import simpy
from workshop_sim.engine import ResourceManager


def test_blocked_request_protects_all_of_its_resources():
    """An urgent request needing stand + 2 people must not lose the stand to a
    lower-priority request that needs the stand alone while the people are busy."""
    env = simpy.Environment()
    rm = ResourceManager(env, {"stand": 1, "people": 2})
    granted = []

    def asker(name, needs, priority, delay):
        yield env.timeout(delay)
        yield rm.request(needs, priority)
        granted.append((name, env.now))
        yield env.timeout(10)
        rm.release(needs)

    env.process(asker("busy", {"people": 2}, 0, 0))                 # people occupied until t=10
    env.process(asker("urgent", {"stand": 1, "people": 2}, 1, 1))   # needs both
    env.process(asker("low", {"stand": 1}, 2, 2))                    # stand only, lower priority
    env.run()
    order = [n for n, _ in granted]
    assert order == ["busy", "urgent", "low"]
    assert dict(granted)["low"] >= dict(granted)["urgent"] + 10  # waited for urgent to finish


def test_version_is_reported(scenario):
    assert run_simulation(scenario([job("J", ("glm_assembly", 1))]))["simulation_version"] == "0.7.1"


def test_replacement_time_can_follow_working_hours(scenario):
    line = {"template_id": "nipple_assembly", "quantity": 1, "force_pressure_failures": 1}

    def retest_start(working):
        sc = scenario([job("J", (line, 1))])
        sc["config"]["start_datetime"] = "2026-11-25T15:00"
        sc["config"]["pressure_test_failure"]["replacement_uses_working_time"] = working
        pts = [h for h in run_simulation(sc)["activity_history"] if h["activity_key"] == "pressure_test"]
        return pts[1]["start"]

    assert retest_start(False) == "2026-11-26T08:00"   # 240 clock minutes run through the evening
    assert retest_start(True) == "2026-11-26T11:16"    # 59 min today + 181 working min tomorrow (tea break included)
