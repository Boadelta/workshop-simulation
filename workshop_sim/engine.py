"""SimPy workshop model, v0.7.

Flow per assembly (route is configurable per assembly template):
  items: technical inspection (+ additional checks)   -- one task per item
  join:  all items done
  assembly: make-up -> torquing (if required) -> pressure test (failure,
            replacement, retest) -> final verification; outsourced steps are
            plain waits.

Activities draw on shared resource pools (whole requests are granted
atomically, so partial holds cannot deadlock) and consume working time only:
they pause at breaks and between shifts.
"""
import csv
import json
import random
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

import simpy

from .validation import ensure_valid, is_external, parse_dt
from .workcalendar import EPS, WorkCalendar


@dataclass
class ActivityRecord:
    job_id: str
    well_name: str
    assembly: str
    entity: str            # "item", "assembly" or "external"
    item: str
    activity_key: str
    activity_name: str
    group: str
    attempt: int
    requested_minute: float
    start_minute: float
    finish_minute: float
    processing_minutes: float
    queue_wait_minutes: float      # waiting for resources
    calendar_wait_minutes: float   # waiting for working time after resources were granted
    requested: str
    start: str
    finish: str


class ResourceManager:
    """Priority pools that grant a whole multi-resource request at once.

    Dispatch is deferred until every other event due at the same instant has
    run, so priority is judged on the complete queue and not on whichever
    request happened to arrive first. A request that cannot be met blocks
    lower-priority requests for the same resources (no overtaking), which
    stops small tasks starving a larger, more urgent one. All resources of a
    blocked request are protected, so work needing only some of them cannot
    slip past it.
    """

    def __init__(self, env, capacities):
        self.env = env
        self.capacity = dict(capacities)
        self.free = dict(capacities)
        self.waiting = []
        self._seq = 0
        self._scheduled = False
        self.busy_unit_minutes = defaultdict(float)

    def request(self, needs, priority):
        event = self.env.event()
        self._seq += 1
        self.waiting.append((priority, self._seq, dict(needs), event))
        self.waiting.sort(key=lambda w: (w[0], w[1]))
        self._schedule()
        return event

    def release(self, needs):
        for rid, units in needs.items():
            self.free[rid] += units
        self._schedule()

    def _schedule(self):
        if self._scheduled:
            return
        self._scheduled = True
        tick = self.env.timeout(0)
        tick.callbacks.append(self._run)

    def _run(self, _event):
        if self.env.peek() <= self.env.now:  # other events still due now: go last
            tick = self.env.timeout(0)
            tick.callbacks.append(self._run)
            return
        self._scheduled = False
        self._dispatch()

    def _dispatch(self):
        blocked_on = set()
        for entry in list(self.waiting):
            _, _, needs, event = entry
            if any(r in blocked_on for r in needs):
                continue  # a higher-priority request is still collecting this resource
            if all(self.free[r] >= u for r, u in needs.items()):
                for r, u in needs.items():
                    self.free[r] -= u
                self.waiting.remove(entry)
                event.succeed()
            else:
                blocked_on.update(needs)  # protect all of its resources, not just the short ones


def _date_key(value):
    return parse_dt(value) if value else parse_dt("9999-12-31")


def run_simulation(scenario, output_dir=None, start_datetime=None, seed=None):
    ensure_valid(scenario)
    cfg, tools = scenario["config"], {t["id"]: t for t in scenario["tools"]}
    templates, jobs = scenario["assemblies"], scenario["jobs"]
    acts = cfg["activities"]
    start_dt = parse_dt(start_datetime or cfg["start_datetime"])
    cal = WorkCalendar(cfg["calendar"], start_dt)
    rng = random.Random(cfg.get("random_seed", 1) if seed is None else seed)
    fail_cfg = cfg.get("pressure_test_failure", {})

    env = simpy.Environment()
    rm = ResourceManager(env, {k: int(v["capacity"]) for k, v in cfg["resources"].items()})

    ranked = sorted(enumerate(jobs), key=lambda x: (
        _date_key(x[1].get("load_out_date")), _date_key(x[1].get("handover_date")), x[0]))
    priority = {j["job_id"]: rank for rank, (_, j) in enumerate(ranked)}

    history, events, assembly_results = [], [], []

    def minutes_from_start(value):
        if not value:
            return 0.0
        return max(0.0, (parse_dt(value) - start_dt).total_seconds() / 60)

    def iso(t):
        return cal.to_dt(t).isoformat(timespec="minutes")

    def record(job, inst, entity, item, key, name, group, attempt, ready, start, finish, minutes, calendar_wait):
        queue_wait = max(0.0, start - ready - calendar_wait)
        history.append(ActivityRecord(
            job["job_id"], job["well_name"], inst["name"], entity, item, key, name, str(group),
            attempt, round(ready, 2), round(start, 2), round(finish, 2), float(minutes),
            round(queue_wait, 2), round(calendar_wait, 2),
            iso(ready), iso(start), iso(finish)))

    def do_activity(job, inst, key, minutes, entity, item, group, attempt=1):
        """Wait for working time, then for resources, then work through `minutes`.

        Resources are never held while the workshop is closed: a grant that
        lands outside working hours is handed back and requested again when
        the next shift opens."""
        needs = acts[key]["resources"]
        ready, calendar_wait = env.now, 0.0
        while True:
            opens = cal.next_work_time(env.now)
            if opens > env.now + EPS:
                calendar_wait += opens - env.now
                yield env.timeout(opens - env.now)
            yield rm.request(needs, priority[job["job_id"]])
            if cal.next_work_time(env.now) - env.now <= EPS:
                break
            rm.release(needs)
        start = env.now
        finish = cal.finish_time(start, minutes)
        yield env.timeout(max(0.0, finish - start))
        rm.release(needs)
        for rid, units in needs.items():
            rm.busy_unit_minutes[rid] += units * float(minutes)
        record(job, inst, entity, item, key, acts[key]["name"], group, attempt,
               ready, start, finish, minutes, calendar_wait)

    def wait_until(t):
        if t > env.now:
            yield env.timeout(t - env.now)

    def item_process(job, inst, tool, unit, label, steps):
        arrivals = inst["component_arrivals"]  # "tool_id#n" targets one item, "tool_id" every item of that tool
        stated = arrivals.get(f"{tool['id']}#{unit}") or arrivals.get(tool["id"])
        arrival = max(inst["arrival"], minutes_from_start(stated))
        yield from wait_until(arrival)
        for key in steps:
            if key == "technical_inspection":
                group = str(tool["inspection_group"])
                minutes = acts[key]["groups"][group]
            else:  # additional_quality_checks
                check = tool.get("additional_check")
                if not check:
                    continue
                group, minutes = check["name"], check["minutes"]
            yield from do_activity(job, inst, key, minutes, "item", label, group)

    def assembly_process(job, inst):
        tpl = inst["template"]
        item_steps = [s for s in tpl["route"] if not is_external(s) and acts[s]["level"] == "item"]
        if item_steps:
            procs = []
            for comp in tpl["components"]:
                tool = tools[comp["tool_id"]]
                for n in range(1, int(comp["quantity"]) + 1):
                    label = tool["name"] if comp["quantity"] == 1 else f"{tool['name']} {n}/{comp['quantity']}"
                    procs.append(env.process(item_process(job, inst, tool, n, label, item_steps)))
            yield simpy.events.AllOf(env, procs)
        else:
            yield from wait_until(inst["arrival"])
        items_done = env.now
        unresolved = False

        for step in tpl["route"]:
            if is_external(step):
                requested = env.now
                yield env.timeout(float(step["turnaround_minutes"]))
                record(job, inst, "external", step["name"], "external_service", step["name"], "-", 1,
                       requested, requested, env.now, step["turnaround_minutes"], 0.0)
                continue
            if acts[step]["level"] == "item":
                continue
            group = str(tpl["groups"][step])
            minutes = acts[step]["groups"][group]
            if step != "pressure_test":
                yield from do_activity(job, inst, step, minutes, "assembly", "", group)
                continue
            attempt = 0
            while True:
                attempt += 1
                yield from do_activity(job, inst, step, minutes, "assembly", "", group, attempt)
                if attempt <= inst["force_failures"]:
                    failed = True
                else:
                    p = float(fail_cfg.get("probability", 0))
                    failed = p > 0 and rng.random() < p
                if not failed:
                    break
                if attempt > int(fail_cfg.get("max_retests", 0)):
                    unresolved = True
                    events.append({"minute": round(env.now, 2), "time": iso(env.now), "job_id": job["job_id"],
                                   "assembly": inst["name"], "event": f"Pressure test failed {attempt} times (retest allowance used up); assembly is UNRESOLVED and is not ready."})
                    break
                events.append({"minute": round(env.now, 2), "time": iso(env.now), "job_id": job["job_id"],
                               "assembly": inst["name"], "event": f"Pressure test attempt {attempt} failed; component replacement then retest."})
                replacement = float(fail_cfg.get("replacement_minutes", 0))
                if fail_cfg.get("replacement_uses_working_time"):
                    replacement = cal.finish_time(env.now, replacement) - env.now
                yield env.timeout(max(0.0, replacement))
            if unresolved:
                break
        tests = attempt if "pressure_test" in tpl["route"] else 0
        assembly_results.append({
            "job_id": job["job_id"], "well_name": job["well_name"], "assembly": inst["name"],
            "template_id": tpl["id"], "status": "unresolved" if unresolved else "ready",
            "items_inspected_minute": round(items_done, 2),
            "ready_minute": None if unresolved else round(env.now, 2),
            "ready": None if unresolved else iso(env.now),
            "pressure_test_attempts": tests,
        })

    for _, job in ranked:
        totals = defaultdict(int)
        for ja in job["assemblies"]:
            totals[ja["template_id"]] += int(ja.get("quantity", 1))
        counters = defaultdict(int)
        for ja in job["assemblies"]:
            tpl = templates[ja["template_id"]]
            for _ in range(int(ja.get("quantity", 1))):
                counters[tpl["id"]] += 1
                name = tpl["name"] if totals[tpl["id"]] == 1 else f"{tpl['name']} #{counters[tpl['id']]}"
                inst = {
                    "name": name, "template": tpl,
                    "arrival": minutes_from_start(ja.get("material_arrival")),
                    "component_arrivals": ja.get("component_arrivals") or {},
                    "force_failures": int(ja.get("force_pressure_failures", 0)),
                }
                env.process(assembly_process(job, inst))
    env.run()

    # ---- results -------------------------------------------------------
    by_job = defaultdict(list)
    for a in assembly_results:
        by_job[a["job_id"]].append(a)
    jobs_out = []
    for job in jobs:
        rows = by_job[job["job_id"]]
        unresolved = [r["assembly"] for r in rows if r["status"] != "ready"]
        out = {
            "job_id": job["job_id"], "well_name": job["well_name"],
            "assembly_count": len(rows),
            "status": "not_ready" if unresolved else "ready",
            "unresolved_assemblies": unresolved,
            "completion_minute": None, "completion": None, "last_finishing_assembly": None,
            "load_out_date": job.get("load_out_date"), "handover_date": job.get("handover_date"),
            "meets_handover": False if unresolved and job.get("handover_date") else None,
            "days_late": None, "days_before_load_out": None,
        }
        if not unresolved:
            last = max(rows, key=lambda r: r["ready_minute"])
            done = cal.to_dt(last["ready_minute"])
            out.update(completion_minute=last["ready_minute"], completion=last["ready"],
                       last_finishing_assembly=last["assembly"])
            if job.get("handover_date"):
                due = parse_dt(job["handover_date"]).date()
                out["meets_handover"] = done.date() <= due
                out["days_late"] = max(0, (done.date() - due).days)
            if job.get("load_out_date"):
                out["days_before_load_out"] = (parse_dt(job["load_out_date"]).date() - done.date()).days
        jobs_out.append(out)

    ready_jobs = [j for j in jobs_out if j["status"] == "ready"]
    all_ready = len(ready_jobs) == len(jobs_out)
    overall = max((j["completion_minute"] for j in ready_jobs), default=None)
    horizon = max((h.finish_minute for h in history), default=0.0)
    working = cal.working_minutes_between(0, horizon)
    utilisation = []
    for rid, r in cfg["resources"].items():
        capacity = int(r["capacity"])
        busy = rm.busy_unit_minutes.get(rid, 0.0)
        utilisation.append({
            "resource_id": rid, "resource_name": r["name"], "capacity": capacity,
            "busy_unit_minutes": round(busy, 1),
            "utilisation_pct": round(100 * busy / (capacity * working), 1) if working else 0.0,
        })

    activity_summary, bottlenecks = [], []
    for key, a in acts.items():
        rows = [h for h in history if h.activity_key == key]
        if not rows:
            continue
        waited = [h for h in rows if h.queue_wait_minutes > 0.001]
        total_wait = sum(h.queue_wait_minutes for h in rows)
        activity_summary.append({
            "activity_key": key, "activity_name": a["name"], "level": a["level"],
            "activities_completed": len(rows), "activities_that_waited": len(waited),
            "total_queue_wait_minutes": round(total_wait, 2),
            "total_processing_minutes": round(sum(h.processing_minutes for h in rows), 2),
            "resources": a["resources"],
        })
        if waited:
            bottlenecks.append({
                "activity_key": key, "activity_name": a["name"],
                "activities_that_waited": len(waited),
                "total_queue_wait_minutes": round(total_wait, 2),
                "average_queue_wait_minutes": round(total_wait / len(waited), 2),
            })
    ext = [h for h in history if h.entity == "external"]
    if ext:
        activity_summary.append({
            "activity_key": "external_service", "activity_name": "Outsourced services", "level": "assembly",
            "activities_completed": len(ext), "activities_that_waited": 0,
            "total_queue_wait_minutes": 0, "total_processing_minutes": round(sum(h.processing_minutes for h in ext), 2),
            "resources": {},
        })

    result = {
        "simulation_version": "0.7.1",
        "time_unit": "elapsed clock minutes since start_datetime (breaks and off-shift time included); clock times follow the configured calendar",
        "start_datetime": start_dt.isoformat(timespec="minutes"),
        "job_count": len(jobs),
        "assembly_count": len(assembly_results),
        "ready_assembly_count": sum(1 for a in assembly_results if a["status"] == "ready"),
        "all_jobs_ready": all_ready,
        "unresolved_assemblies": [a for a in assembly_results if a["status"] != "ready"],
        "overall_workshop_completion_minute": overall if all_ready else None,
        "overall_workshop_completion": iso(overall) if (all_ready and overall is not None) else None,
        "last_ready_job_completion_minute": overall,
        "last_ready_job_completion": iso(overall) if overall is not None else None,
        "horizon_minute": round(horizon, 2),
        "horizon": iso(horizon),
        "jobs": sorted(jobs_out, key=lambda x: (x["completion_minute"] is None, x["completion_minute"] or 0)),
        "assemblies": sorted(assembly_results, key=lambda x: (x["ready_minute"] is None, x["ready_minute"] or 0)),
        "activity_summary": activity_summary,
        "resource_utilisation": utilisation,
        "bottleneck_summary": sorted(bottlenecks, key=lambda x: x["total_queue_wait_minutes"], reverse=True),
        "events": events,
        "activity_history": [asdict(h) for h in sorted(history, key=lambda h: (h.start_minute, h.finish_minute))],
        "configuration_snapshot": json.loads(json.dumps(scenario)),
    }
    if output_dir:
        _write_outputs(result, Path(output_dir))
    return result


def _write_outputs(result, output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "simulation_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    for filename, rows in [
        ("job_completion.csv", result["jobs"]),
        ("assembly_completion.csv", result["assemblies"]),
        ("activity_summary.csv", [{k: v for k, v in r.items() if k != "resources"} for r in result["activity_summary"]]),
        ("resource_utilisation.csv", result["resource_utilisation"]),
        ("bottleneck_summary.csv", result["bottleneck_summary"]),
        ("activity_history.csv", result["activity_history"]),
    ]:
        if rows:
            with (output_dir / filename).open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
        else:
            (output_dir / filename).write_text("", encoding="utf-8")
