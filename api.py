from __future__ import annotations

import copy
import csv
import io
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Body, Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from storage import Conflict, InvalidData, NotFound, StorageError, get_storage
from workshop_sim import run_simulation, seed, validate_scenario

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"

# PostgreSQL session dependency (used by the connection test endpoint). The import
# is guarded so the app still starts where SQLAlchemy is not installed.
try:
    from sqlalchemy import text
    from sqlalchemy.orm import Session
    from database.connection import get_db
except ImportError as _db_import_error:
    DB_IMPORT_ERROR = str(_db_import_error)
    Session = Any

    def text(sql):
        return sql

    def get_db():
        raise HTTPException(status_code=503, detail=f"Database support is not set up: {DB_IMPORT_ERROR}")

# The storage backend: PostgreSQL when DATABASE_URL is configured, otherwise the JSON files.
store = get_storage()
print(f"Storage backend: {store.backend}")


def current(**overrides):
    scenario = store.load_scenario()
    scenario.update(overrides)
    return scenario


def check(status=400, **overrides):
    """Validate the whole data set with the proposed change applied."""
    scenario = current(**overrides)
    errors = validate_scenario(scenario, require_jobs=False)
    if errors:
        raise HTTPException(status_code=status, detail=" ".join(errors))
    return scenario


def slug(text_value):
    return re.sub(r"[^a-z0-9]+", "_", text_value.lower()).strip("_") or uuid.uuid4().hex[:6]


@asynccontextmanager
async def lifespan(_app):
    store.ensure_seeded()   # fail at start-up, with a clear message, if the database is not ready
    yield


app = FastAPI(title="Completion Workshop Simulation API", version="0.8.1", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.exception_handler(NotFound)
async def _not_found(_request, exc):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(Conflict)
async def _conflict(_request, exc):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidData)
async def _invalid_data(_request, exc):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(StorageError)
async def _storage_error(_request, exc):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/")
def home():
    return FileResponse(FRONTEND / "index.html")


@app.get("/api/storage")
def storage_info():
    return {"backend": store.backend}


# ---- configuration (activities, groups, resources, calendar, failure rules) ----
@app.get("/api/config")
def get_config():
    return store.get_config()


@app.put("/api/config")
def update_config(payload: dict):
    old = store.get_config()
    payload.setdefault("assumptions", old.get("assumptions", []))
    check(config=payload)
    store.save_config(payload)
    return {"message": "Configuration saved.", "config": payload}


@app.get("/api/assumptions")
def assumptions():
    cfg, items = store.get_config(), []
    items += [{"scope": "Configuration", "text": t} for t in cfg.get("assumptions", [])]
    for a in store.get_assemblies().values():
        items += [{"scope": a["name"], "text": t} for t in a.get("assumptions", [])]
    for t in store.get_tools():
        if (t.get("additional_check") or {}).get("placeholder"):
            items.append({"scope": t["name"], "text": f"{t['additional_check']['name']} time is a placeholder."})
    return items


# ---- tool register ----
@app.get("/api/tools")
def get_tools():
    return store.get_tools()


@app.post("/api/tools")
def add_tool(payload: dict):
    tools = store.get_tools()
    payload["id"] = payload.get("id") or slug(payload.get("name", ""))
    if any(t["id"] == payload["id"] for t in tools):
        raise HTTPException(status_code=409, detail="That tool already exists.")
    payload["inspection_group"] = str(payload.get("inspection_group", "1"))
    check(tools=tools + [payload])
    store.upsert_tool(payload)
    return payload


@app.put("/api/tools/{tool_id}")
def update_tool(tool_id: str, payload: dict):
    tools = store.get_tools()
    if not any(t["id"] == tool_id for t in tools):
        raise HTTPException(status_code=404, detail="Tool not found.")
    payload["id"] = tool_id
    payload["inspection_group"] = str(payload.get("inspection_group", "1"))
    check(tools=[payload if t["id"] == tool_id else t for t in tools])
    store.upsert_tool(payload)
    return payload


@app.delete("/api/tools/{tool_id}")
def delete_tool(tool_id: str):
    if not any(t["id"] == tool_id for t in store.get_tools()):
        raise HTTPException(status_code=404, detail="Tool not found.")
    users = [a["name"] for a in store.get_assemblies().values()
             if any(c["tool_id"] == tool_id for c in a["components"])]
    if users:
        raise HTTPException(status_code=409, detail=f"Tool is used by: {', '.join(users)}.")
    store.delete_tool(tool_id)
    return {"message": "Tool deleted."}


# ---- assembly templates (standard and custom) ----
@app.get("/api/assemblies")
def get_assemblies():
    return list(store.get_assemblies().values())


@app.post("/api/assemblies")
def add_assembly(payload: dict):
    assemblies = store.get_assemblies()
    payload["id"] = payload.get("id") or slug(payload.get("name", ""))
    if payload["id"] in assemblies:
        raise HTTPException(status_code=409, detail="An assembly with that name already exists.")
    payload["standard"] = False
    payload.setdefault("assumptions", [])
    assemblies[payload["id"]] = payload
    check(assemblies=assemblies)
    store.upsert_assembly(payload)
    return payload


@app.post("/api/assemblies/{assembly_id}/clone")
def clone_assembly(assembly_id: str, payload: dict = Body(default=None)):
    assemblies = store.get_assemblies()
    if assembly_id not in assemblies:
        raise HTTPException(status_code=404, detail="Assembly not found.")
    copy_ = copy.deepcopy(assemblies[assembly_id])
    name = (payload or {}).get("name") or f"{copy_['name']} (custom)"
    copy_.update(id=slug(name), name=name, standard=False, assumptions=[])
    if copy_["id"] in assemblies:
        raise HTTPException(status_code=409, detail="An assembly with that name already exists.")
    store.upsert_assembly(copy_)
    return copy_


@app.put("/api/assemblies/{assembly_id}")
def update_assembly(assembly_id: str, payload: dict):
    assemblies = store.get_assemblies()
    if assembly_id not in assemblies:
        raise HTTPException(status_code=404, detail="Assembly not found.")
    payload["id"], payload["standard"] = assembly_id, assemblies[assembly_id].get("standard", False)
    payload["assumptions"] = assemblies[assembly_id].get("assumptions", []) if payload["standard"] else []
    assemblies[assembly_id] = payload
    check(assemblies=assemblies)
    store.upsert_assembly(payload)
    return payload


@app.post("/api/assemblies/{assembly_id}/reset")
def reset_assembly(assembly_id: str):
    defaults = seed.default_assemblies()
    if assembly_id not in defaults:
        raise HTTPException(status_code=400, detail="Only standard assemblies have defaults to reset to.")
    assemblies = store.get_assemblies()
    assemblies[assembly_id] = defaults[assembly_id]
    check(assemblies=assemblies)
    store.upsert_assembly(defaults[assembly_id])
    return defaults[assembly_id]


@app.delete("/api/assemblies/{assembly_id}")
def delete_assembly(assembly_id: str):
    assemblies = store.get_assemblies()
    if assembly_id not in assemblies:
        raise HTTPException(status_code=404, detail="Assembly not found.")
    if assemblies[assembly_id].get("standard"):
        raise HTTPException(status_code=409, detail="Standard assemblies cannot be deleted; clone one to make a custom version.")
    if any(ja["template_id"] == assembly_id for j in store.get_jobs() for ja in j["assemblies"]):
        raise HTTPException(status_code=409, detail="A saved job still uses this assembly.")
    store.delete_assembly(assembly_id)
    return {"message": "Assembly deleted."}


# ---- jobs ----
@app.get("/api/sample-job")
def sample_job():
    return seed.SAMPLE_JOB


@app.get("/api/jobs")
def get_jobs():
    return store.get_jobs()


def _prepare_job(payload):
    payload["job_id"] = payload.get("job_id") or f"JOB-{uuid.uuid4().hex[:6].upper()}"
    for ja in payload.get("assemblies", []):
        ja["quantity"] = int(ja.get("quantity", 1))
    return payload


@app.post("/api/jobs")
def add_job(payload: dict):
    jobs = store.get_jobs()
    _prepare_job(payload)
    if any(j["job_id"] == payload["job_id"] for j in jobs):
        raise HTTPException(status_code=409, detail="That job ID already exists.")
    check(jobs=jobs + [payload])
    store.upsert_job(payload)
    return payload


@app.put("/api/jobs/{job_id}")
def update_job(job_id: str, payload: dict):
    jobs = store.get_jobs()
    if not any(j["job_id"] == job_id for j in jobs):
        raise HTTPException(status_code=404, detail="Job not found.")
    payload["job_id"] = job_id
    _prepare_job(payload)
    check(jobs=[payload if j["job_id"] == job_id else j for j in jobs])
    store.upsert_job(payload)
    return payload


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str):
    store.delete_job(job_id)
    return {"message": "Job deleted."}


# ---- simulations ----
@app.post("/api/simulations")
def create_simulation(payload: dict[str, Any] = Body(default=None)):
    payload = payload or {}
    scenario = current()
    try:
        errors = validate_scenario(scenario)
        if errors:
            raise ValueError(" ".join(errors))
        seed_value = payload.get("seed")
        result = run_simulation(
            scenario, start_datetime=payload.get("start_datetime") or None,
            seed=int(seed_value) if seed_value not in (None, "") else None)
    except Exception as exc:  # surface validation and calendar problems to the UI
        raise HTTPException(status_code=400, detail=str(exc))
    now = datetime.now(timezone.utc)
    run_id = now.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    result["run_id"], result["created_at"] = run_id, now.isoformat()
    store.save_run(result)
    return result


@app.get("/api/simulations")
def list_simulations():
    return store.list_runs()


@app.get("/api/simulations/{run_id}")
def get_simulation(run_id: str):
    return store.get_run(run_id)


@app.get("/api/simulations/{run_id}/history.csv")
def export_history(run_id: str):
    rows = store.get_run(run_id)["activity_history"]
    buffer = io.StringIO()
    if rows:
        writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    buffer.seek(0)
    return StreamingResponse(iter([buffer.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename={run_id}-history.csv"})


# ---- database connection test ----
@app.get("/api/database-status")
def database_status(db: Session = Depends(get_db)):
    try:
        row = db.execute(text("SELECT current_database(), current_user")).fetchone()
    except Exception as exc:  # e.g. PostgreSQL stopped or credentials changed
        raise HTTPException(status_code=503, detail=f"Database connection failed: {type(exc).__name__}")
    return {"status": "connected", "database": row[0], "user": row[1]}
