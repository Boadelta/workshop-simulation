"""Validation for configuration, tools, assembly templates and jobs.

Everything is plain dict/list data, so the same checks serve the API and the
engine. ``validate_scenario`` returns a list of human-readable problems.
"""
from datetime import datetime
from .workcalendar import hm
from .seed import ITEM_ACTIVITIES


# Maximum text lengths, matching the database columns (database/models.py), so that bad
# input is refused with a clear message instead of failing inside PostgreSQL.
MAX_ID, MAX_NAME, MAX_GROUP, MAX_DATE, MAX_ITEM_KEY = 100, 200, 20, 40, 150


def _too_long(value, limit):
    return value is not None and len(str(value)) > limit


def parse_dt(value):
    """ISO date or datetime -> naive datetime; raises ValueError if invalid."""
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        raise ValueError(f"Invalid date/time '{value}'. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM.")


def _positive(x):
    try:
        return float(x) > 0
    except (TypeError, ValueError):
        return False


def is_external(step):
    return isinstance(step, dict)


def validate_config(cfg):
    errs = []
    try:
        parse_dt(cfg.get("start_datetime"))
    except ValueError as exc:
        errs.append(str(exc))
    cal = cfg.get("calendar", {})
    if not cal.get("shifts"):
        errs.append("Calendar needs at least one shift.")
    if not cal.get("working_days"):
        errs.append("Calendar needs at least one working day.")
    for kind in ("shifts", "breaks"):
        for item in cal.get(kind, []):
            try:
                if not 0 <= hm(item["start"]) < hm(item["end"]) <= 1440:
                    errs.append(f"{kind[:-1].title()} {item} must start before it ends, within one day.")
            except (KeyError, ValueError):
                errs.append(f"{kind[:-1].title()} {item} needs 'start' and 'end' as HH:MM.")
    resources = cfg.get("resources", {})
    for rid, r in resources.items():
        if int(r.get("capacity", 0)) < 1:
            errs.append(f"Resource '{r.get('name', rid)}' needs a capacity of at least 1.")
    acts = cfg.get("activities", {})
    if not acts:
        errs.append("At least one activity is required.")
    for key, a in acts.items():
        name = a.get("name", key)
        if a.get("level") not in ("item", "assembly"):
            errs.append(f"{name}: level must be 'item' or 'assembly'.")
        if a.get("level") == "item" and key not in ITEM_ACTIVITIES:
            errs.append(f"{name}: only technical inspection and additional quality checks can be item-level.")
        if key != "additional_quality_checks" and not a.get("groups"):
            errs.append(f"{name}: needs at least one duration group.")
        for g, minutes in a.get("groups", {}).items():
            if _too_long(g, MAX_GROUP):
                errs.append(f"{name}: group name '{g}' is too long (max {MAX_GROUP} characters).")
            if not _positive(minutes):
                errs.append(f"{name}: Group {g} needs a positive time in minutes.")
        for rid, units in a.get("resources", {}).items():
            if rid not in resources:
                errs.append(f"{name}: unknown resource '{rid}'.")
            elif int(units) > int(resources[rid]["capacity"]):
                errs.append(f"{name}: needs {units} of '{resources[rid]['name']}' but only {resources[rid]['capacity']} exist.")
            elif int(units) < 1:
                errs.append(f"{name}: resource units must be at least 1 (remove the resource instead).")
    order = cfg.get("activity_order", [])
    for key in order:
        if key not in acts:
            errs.append(f"activity_order lists unknown activity '{key}'.")
    for key in cfg.get("mandatory_activities", []):
        if key not in acts:
            errs.append(f"mandatory_activities lists unknown activity '{key}'.")
    f = cfg.get("pressure_test_failure", {})
    if not 0 <= float(f.get("probability", 0)) <= 1:
        errs.append("Pressure-test failure probability must be between 0 and 1.")
    if float(f.get("replacement_minutes", 0)) < 0 or int(f.get("max_retests", 0)) < 0:
        errs.append("Replacement minutes and max retests cannot be negative.")
    return errs


def validate_tools(tools, cfg):
    errs, seen = [], set()
    groups = cfg.get("activities", {}).get("technical_inspection", {}).get("groups", {})
    for t in tools:
        tid = t.get("id")
        if not tid or not t.get("name"):
            errs.append("Every tool needs an id and a name.")
            continue
        if _too_long(tid, MAX_ID) or _too_long(t["name"], MAX_NAME) or _too_long(t.get("inspection_group"), MAX_GROUP) \
                or _too_long((t.get("additional_check") or {}).get("name"), MAX_NAME):
            errs.append(f"Tool '{str(t['name'])[:30]}': an id (max {MAX_ID}), name (max {MAX_NAME}) or group (max {MAX_GROUP}) is too long.")
        if tid in seen:
            errs.append(f"Duplicate tool id '{tid}'.")
        seen.add(tid)
        if str(t.get("inspection_group")) not in groups:
            errs.append(f"Tool '{t['name']}': inspection group '{t.get('inspection_group')}' does not exist.")
        check = t.get("additional_check")
        if check and not _positive(check.get("minutes")):
            errs.append(f"Tool '{t['name']}': additional check needs positive minutes.")
    return errs


def validate_assemblies(assemblies, tools, cfg):
    errs = []
    acts = cfg.get("activities", {})
    tool_ids = {t["id"] for t in tools}
    for tid, a in assemblies.items():
        label = a.get("name", tid)
        if a.get("id") != tid:
            errs.append(f"Assembly '{label}': id mismatch.")
        if not a.get("name"):
            errs.append(f"Assembly '{tid}' needs a name.")
        if _too_long(tid, MAX_ID) or _too_long(a.get("name"), MAX_NAME):
            errs.append(f"Assembly '{str(label)[:30]}': the id (max {MAX_ID}) or name (max {MAX_NAME}) is too long.")
        if any(_too_long(g, MAX_GROUP) for g in a.get("groups", {}).values()) or \
                any(is_external(x) and _too_long(x.get("name"), MAX_NAME) for x in a.get("route", [])):
            errs.append(f"Assembly '{str(label)[:30]}': a group (max {MAX_GROUP}) or outsourced step name (max {MAX_NAME}) is too long.")
        comps = a.get("components", [])
        for c in comps:
            if c.get("tool_id") not in tool_ids:
                errs.append(f"Assembly '{label}' uses unknown tool '{c.get('tool_id')}'.")
            if int(c.get("quantity", 0)) < 1:
                errs.append(f"Assembly '{label}': component quantities must be at least 1.")
        route = a.get("route", [])
        if not route:
            errs.append(f"Assembly '{label}' needs a route.")
        names = [x for x in route if not is_external(x)]
        dupes = sorted({x for x in names if names.count(x) > 1})
        if dupes:
            errs.append(f"Assembly '{label}': route repeats {', '.join(acts.get(d, {}).get('name', str(d)) for d in dupes)}.")
        if "additional_quality_checks" in names:
            if "technical_inspection" not in names:
                errs.append(f"Assembly '{label}': Additional Quality Checks need Technical Inspection in the route.")
            elif names.index("additional_quality_checks") < names.index("technical_inspection"):
                errs.append(f"Assembly '{label}': Technical Inspection must come before Additional Quality Checks.")
        for key in cfg.get("mandatory_activities", []):
            if key in acts and key not in names and not (key == "technical_inspection" and not comps):
                errs.append(f"Assembly '{label}': {acts[key]['name']} is required in every route.")
        seen_assembly_level = False
        for step in route:
            if is_external(step):
                if step.get("type") != "external" or not step.get("name") or not _positive(step.get("turnaround_minutes")):
                    errs.append(f"Assembly '{label}': an outsourced step needs a name and positive turnaround minutes.")
                seen_assembly_level = True
                continue
            if step not in acts:
                errs.append(f"Assembly '{label}': route uses unknown activity '{step}'.")
                continue
            if acts[step]["level"] == "item":
                if seen_assembly_level:
                    errs.append(f"Assembly '{label}': item-level '{acts[step]['name']}' must come before assembly-level steps.")
                if not comps:
                    errs.append(f"Assembly '{label}': needs components for {acts[step]['name']}.")
            else:
                seen_assembly_level = True
                group = str(a.get("groups", {}).get(step, ""))
                if group not in acts[step]["groups"]:
                    errs.append(f"Assembly '{label}': needs a valid group for {acts[step]['name']}.")
    return errs


def validate_jobs(jobs, assemblies):
    errs, seen = [], set()
    for j in jobs:
        jid = j.get("job_id")
        if not jid:
            errs.append("Every job needs a job ID.")
            continue
        if jid in seen:
            errs.append(f"Duplicate job ID '{jid}'.")
        seen.add(jid)
        if not j.get("well_name"):
            errs.append(f"Job {jid} needs a well name.")
        if _too_long(jid, MAX_ID) or _too_long(j.get("well_name"), MAX_NAME) \
                or _too_long(j.get("load_out_date"), MAX_DATE) or _too_long(j.get("handover_date"), MAX_DATE):
            errs.append(f"Job {str(jid)[:30]}: the job ID (max {MAX_ID}), well name (max {MAX_NAME}) or a date is too long.")
        for field in ("load_out_date", "handover_date"):
            if j.get(field):
                try:
                    parse_dt(j[field])
                except ValueError as exc:
                    errs.append(f"Job {jid}: {exc}")
        if not j.get("assemblies"):
            errs.append(f"Job {jid} needs at least one assembly.")
        for ja in j.get("assemblies", []):
            if ja.get("template_id") not in assemblies:
                errs.append(f"Job {jid} uses unknown assembly '{ja.get('template_id')}'.")
            if int(ja.get("quantity", 1)) < 1:
                errs.append(f"Job {jid}: quantity must be at least 1.")
            if int(ja.get("force_pressure_failures", 0)) < 0:
                errs.append(f"Job {jid}: forced failures cannot be negative.")
            if _too_long(ja.get("material_arrival"), MAX_DATE) or any(
                    _too_long(k, MAX_ITEM_KEY) or _too_long(v, MAX_DATE) for k, v in (ja.get("component_arrivals") or {}).items()):
                errs.append(f"Job {str(jid)[:30]}: an arrival time or item key is too long.")
            tpl = assemblies.get(ja.get("template_id"))
            if tpl:
                allowed = set()
                for c in tpl.get("components", []):
                    allowed.add(c["tool_id"])
                    allowed.update(f"{c['tool_id']}#{n}" for n in range(1, int(c.get("quantity", 1)) + 1))
                for key in (ja.get("component_arrivals") or {}):
                    if key not in allowed:
                        errs.append(f"Job {jid}: arrival key '{key}' is not an item of {tpl['name']}.")
            for value in [ja.get("material_arrival"), *(ja.get("component_arrivals") or {}).values()]:
                if value:
                    try:
                        parse_dt(value)
                    except ValueError as exc:
                        errs.append(f"Job {jid}: {exc}")
    return errs


def validate_scenario(scenario, require_jobs=True):
    try:
        return _validate_scenario(scenario, require_jobs)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        return [f"Data is incomplete or malformed ({type(exc).__name__}: {exc}). Check numbers, required fields and references."]


def _validate_scenario(scenario, require_jobs=True):
    errs = validate_config(scenario["config"])
    if errs:
        return errs  # later checks depend on a sound configuration
    errs += validate_tools(scenario["tools"], scenario["config"])
    errs += validate_assemblies(scenario["assemblies"], scenario["tools"], scenario["config"])
    jobs = scenario.get("jobs", [])
    if require_jobs and not jobs:
        errs.append("Add at least one job before running.")
    errs += validate_jobs(jobs, scenario["assemblies"])
    return errs


def ensure_valid(scenario, require_jobs=True):
    errs = validate_scenario(scenario, require_jobs)
    if errs:
        raise ValueError(" ".join(errs))
