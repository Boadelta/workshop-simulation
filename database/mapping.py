"""Pure-Python translation between the application's dicts and flat table rows.

No SQLAlchemy in here: every function takes and returns plain dicts, so the
conversion logic is testable without a database. ``repositories.py`` only moves
these rows in and out of the ORM tables.
"""
from datetime import datetime


# ---------------- tools (one row; the optional additional check is 3 columns) ----------------
def tool_to_row(tool, position):
    check = tool.get("additional_check") or None
    return {
        "id": tool["id"], "name": tool["name"], "inspection_group": str(tool["inspection_group"]),
        "position": position,
        "check_name": check["name"] if check else None,
        "check_minutes": float(check["minutes"]) if check else None,
        "check_placeholder": bool(check.get("placeholder", False)) if check else False,
    }


def row_to_tool(row):
    check = None
    if row["check_name"] is not None:
        check = {"name": row["check_name"], "minutes": row["check_minutes"]}
        if row["check_placeholder"]:
            check["placeholder"] = True
    return {"id": row["id"], "name": row["name"], "inspection_group": row["inspection_group"],
            "additional_check": check}


# ---------------- assembly templates: template + components + ordered route steps ----------------
def template_to_rows(tpl, position):
    template = {"id": tpl["id"], "name": tpl["name"], "standard": bool(tpl.get("standard", False)),
                "position": position, "assumptions": list(tpl.get("assumptions", []))}
    components = [{"tool_id": c["tool_id"], "quantity": int(c["quantity"]), "position": i}
                  for i, c in enumerate(tpl.get("components", []))]
    groups = tpl.get("groups", {})
    steps = []
    for i, step in enumerate(tpl["route"]):
        if isinstance(step, dict):  # outsourced service
            steps.append({"position": i, "kind": "external", "activity_key": None, "group_name": None,
                          "external_name": step["name"], "turnaround_minutes": float(step["turnaround_minutes"])})
        else:
            steps.append({"position": i, "kind": "activity", "activity_key": step,
                          "group_name": str(groups[step]) if step in groups else None,
                          "external_name": None, "turnaround_minutes": None})
    return template, components, steps


def rows_to_template(template, components, steps):
    route, groups = [], {}
    for s in sorted(steps, key=lambda r: r["position"]):
        if s["kind"] == "external":
            route.append({"type": "external", "name": s["external_name"],
                          "turnaround_minutes": s["turnaround_minutes"]})
        else:
            route.append(s["activity_key"])
            if s["group_name"] is not None:
                groups[s["activity_key"]] = s["group_name"]
    return {
        "id": template["id"], "name": template["name"], "standard": template["standard"],
        "components": [{"tool_id": c["tool_id"], "quantity": c["quantity"]}
                       for c in sorted(components, key=lambda r: r["position"])],
        "route": route, "groups": groups, "assumptions": list(template["assumptions"] or []),
    }


# ---------------- jobs: job + assembly lines + per-item arrival times ----------------
def job_to_rows(job, position):
    row = {"job_id": job["job_id"], "well_name": job["well_name"], "position": position,
           "load_out_date": job.get("load_out_date") or None, "handover_date": job.get("handover_date") or None}
    lines = []
    for i, ja in enumerate(job.get("assemblies", [])):
        line = {"template_id": ja["template_id"], "position": i, "quantity": int(ja.get("quantity", 1)),
                "material_arrival": ja.get("material_arrival") or None,
                "force_pressure_failures": int(ja.get("force_pressure_failures", 0))}
        arrivals = [{"item_key": k, "arrival": v} for k, v in (ja.get("component_arrivals") or {}).items() if v]
        lines.append((line, arrivals))
    return row, lines


def rows_to_job(row, lines):
    """`lines` is a list of (line_row, [arrival_rows])."""
    job = {"job_id": row["job_id"], "well_name": row["well_name"],
           "load_out_date": row["load_out_date"], "handover_date": row["handover_date"], "assemblies": []}
    for line, arrivals in sorted(lines, key=lambda x: x[0]["position"]):
        ja = {"template_id": line["template_id"], "quantity": line["quantity"]}
        if line["material_arrival"]:
            ja["material_arrival"] = line["material_arrival"]
        if line["force_pressure_failures"]:
            ja["force_pressure_failures"] = line["force_pressure_failures"]
        if arrivals:
            ja["component_arrivals"] = {a["item_key"]: a["arrival"] for a in arrivals}
        job["assemblies"].append(ja)
    return job


# ---------------- simulation runs: summary row + per-job and per-assembly result rows ----------------
def run_to_rows(result):
    created = result.get("created_at")
    run = {
        "run_id": result["run_id"],
        "created_at": datetime.fromisoformat(created) if isinstance(created, str) else created,
        "start_datetime": result.get("start_datetime"),
        "engine_version": result.get("simulation_version"),
        "job_count": result.get("job_count"), "assembly_count": result.get("assembly_count"),
        "all_jobs_ready": bool(result.get("all_jobs_ready", True)),
        "overall_completion": result.get("overall_workshop_completion"),
        "last_ready_completion": result.get("last_ready_job_completion"),
        "result": result,  # the full engine output, including the configuration snapshot
    }
    jobs = [{"job_id": j["job_id"], "well_name": j.get("well_name"), "status": j.get("status", "ready"),
             "completion": j.get("completion"), "handover_date": j.get("handover_date"),
             "load_out_date": j.get("load_out_date"), "meets_handover": j.get("meets_handover"),
             "days_late": j.get("days_late"), "days_before_load_out": j.get("days_before_load_out"),
             "unresolved_assemblies": list(j.get("unresolved_assemblies", []))}
            for j in result.get("jobs", [])]
    assemblies = [{"job_id": a["job_id"], "assembly": a["assembly"], "template_id": a.get("template_id"),
                   "status": a.get("status", "ready"), "ready": a.get("ready"), "ready_minute": a.get("ready_minute"),
                   "items_inspected_minute": a.get("items_inspected_minute"),
                   "pressure_test_attempts": a.get("pressure_test_attempts", 0)}
                  for a in result.get("assemblies", [])]
    return run, jobs, assemblies


def run_row_summary(run):
    created = run["created_at"]
    return {"run_id": run["run_id"], "created_at": created.isoformat() if hasattr(created, "isoformat") else created,
            "job_count": run["job_count"], "assembly_count": run["assembly_count"],
            "overall_workshop_completion": run["overall_completion"], "all_jobs_ready": run["all_jobs_ready"]}
