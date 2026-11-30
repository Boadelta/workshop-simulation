# Completion Workshop Simulation App v0.8.1

A SimPy discrete-event model of the completion workshop, with a FastAPI backend and a six-page browser UI.
v0.6 reworks the engine and configuration around how the workshop actually runs.

## Start

```bash
python -m venv .venv
# activate the environment
pip install -r requirements.txt
uvicorn api:app --reload
```

Open http://127.0.0.1:8000. Run the tests with `pip install -r requirements-dev.txt && pytest`.

## v0.8.1: database audit fixes

- Input is now checked against the database column sizes (IDs 100 characters, names 200, groups 20, dates 40), so an over-long value gets a clear message instead of a server error on PostgreSQL. If one still reaches the database, it is reported as a clear 400 error.
- The setup guide no longer prints the database password during the `.env` check.
- The engine itself is unchanged and still reports version 0.7.1 in simulation results; the app version is 0.8.1.

## v0.8 changes: PostgreSQL storage

The simulation engine, validation, calendar and the whole frontend are unchanged. Storage now sits behind a small interface (`storage.py`) with two backends:

- **PostgreSQL** (`database/`): used automatically when `DATABASE_URL` is configured (environment variable or `.env`).
- **JSON files** (`json_storage.py`): the original `data/` and `runs/` files, used when no database is configured. The sidebar shows which one is active (*Storage: PostgreSQL* / *Storage: JSON files*), and `GET /api/storage` returns it.

API URLs and response shapes are unchanged. Every simulation run keeps the full result and the configuration snapshot it used (JSONB).

**Tables (11):** `workshop_config` (one JSONB row: activities, groups, resources, calendar, failure rules), `tools` (with the optional additional check), `assembly_templates`, `assembly_components`, `assembly_route_steps`, `jobs`, `job_assemblies`, `job_component_arrivals`, `simulation_runs`, `simulation_job_results`, `simulation_assembly_results`. Foreign keys stop a tool or assembly that is in use from being deleted; deleting a job removes its lines and item arrivals; simulation history survives deleted jobs.

### Setting up PostgreSQL (Windows / pgAdmin)

1. `pip install -r requirements-dev.txt`
2. Copy `.env.example` to `.env` and fill in `DATABASE_URL` (the `workshop_user` login). To create tables as the administrator, also set `ALEMBIC_DATABASE_URL` (the `postgres` login). Passwords with special characters must be URL-encoded.
3. In pgAdmin, connected to `workshop_simulation` as `postgres`, run `database/grants.sql` (lets `workshop_user` read and write data but not change the structure).
4. Create the tables: `alembic upgrade head`
5. Optional, to keep data you already entered in the JSON version: `python -m database.seed_database --import-json` (safe to repeat). Without it, defaults are loaded automatically on first start.
6. `uvicorn api:app --reload`, then check the sidebar says *Storage: PostgreSQL*.
7. `pytest`. The SQL tests run on a temporary SQLite file, so they need no PostgreSQL.

To go back to the JSON files, remove `DATABASE_URL` or set `STORAGE_BACKEND=json`.

## v0.7.1 changes: second review fixes

- **Multi-resource priority.** When an urgent request is waiting (e.g. a make-up stand plus two people), *all* of its resources are protected from lower-priority work, not only the ones currently short.
- **Overall completion is honest.** `overall_workshop_completion` is empty until every job is ready. The last finished job is reported separately as `last_ready_job_completion`.
- **Required activities.** Every assembly route must contain Technical Inspection, Make-up, Pressure Test and Final Verification, so an assembly cannot be reported ready after skipping them. Torquing and Additional Checks stay optional. The list is editable in Activity Configuration.
- **Replacement time** can follow working hours (switch in Activity Configuration; default is clock time).
- **Atomic file writes**, so a crash cannot leave half-written JSON. Older saved configs gain the new settings automatically.
- Simulation results now report the correct engine version.

Overnight shifts: split a night shift at midnight (e.g. 22:00–24:00 and 00:00–06:00); working days apply per calendar day.

## v0.7 changes: simulation accuracy

- **Failed pressure tests stay failed.** When an assembly uses up its retest allowance it is marked **unresolved**: it never reaches Final Verification, is never reported ready, and its job shows **Not ready**. The report lists every unresolved assembly.
- **Priority holds from the first request.** Jobs are ordered by load-out, then handover date, then entry order, and resource grants are decided only after every request due at the same moment is in the queue.
- **No overtaking of urgent work.** A waiting request blocks lower-priority requests for the same resource, so small tasks can no longer starve a larger urgent one (the old engine delayed an urgent final verification by 110 minutes in a test case; now 2).
- **Resources are not held while the workshop is closed.** Tasks wait for opening time first, and a grant that lands outside working hours is handed back. Report columns keep *waiting for resources* and *waiting for working hours* separate.
- **Route validation:** Technical Inspection must precede Additional Quality Checks, checks require inspection, and duplicate steps are rejected. Malformed configuration returns readable messages instead of server errors.
- **Item arrival times** can be set per item (`"pup_joint#2": "2026-11-26T10:00"`) in the Job Management form, or per tool type (`"pup_joint"`), and are preserved when a job is edited.

## v0.6.1 changes

- Sidebar and top bar stay fixed while the page scrolls.
- Duration groups can be removed in Activity Configuration (blocked while a tool or assembly still uses the group, and an activity must keep at least one).
- Simulation Reports show the load-out and handover dates beside each job, with days after handover and days before/after load-out.
- Clearer wording for *forced test failures* (a what-if) and for the *Additional Quality Checks* activity.

## What changed from v0.5

- **Items vs assemblies.** Technical Inspection (and optional Additional Quality Checks) is done **per item**. Make-up, Torquing, Pressure Test and Final Verification are done **per assembly**. Make-up starts only when every item of the assembly has been inspected.
- **Groups are configuration, not job entry.** Inspection groups belong to **tools** (Assembly Library → Tool register). The other four activities' groups belong to the **assembly**. Adding a job only asks which assemblies and how many.
- **Routes are per assembly.** Torquing is skipped for assemblies that cannot be torqued (e.g. Seal unit + SAGS); outsourced services can be added to any route.
- **Resources follow the proposal deck:** shared 4-person inspection/verification pool, bucking machines, pressure-test bays with certified operators, make-up stands and personnel. Whole requests are granted atomically, so shared pools cannot deadlock.
- **Working calendar:** shifts, breaks, non-working days and overtime shifts. Work pauses at breaks and between shifts; results are clock times.
- **Pressure-test failure handling:** failure probability (seeded) or forced failures per job assembly, replacement time, retest.
- **Material arrival** per assembly (or per component via the API's `component_arrivals`), and **outsourced services** as elapsed waiting steps.
- **Custom assemblies:** clone a standard template or build one from scratch. Standard templates can be edited and restored with *Reset to default*.
- **Reports:** clock-time readiness per job and assembly, handover check, schedule (Gantt), resource utilisation, bottlenecks, retest events, CSV export.

## Pages

1. Dashboard
2. Job Management
3. Assembly Library (assemblies, routes, groups, tool register)
4. Activity Configuration (group minutes, resource needs, capacities, calendar, failure rules)
5. Run Simulation
6. Simulation Reports

## Seed data

Times come from the *Workshop Activity Time Register* (Inspection 3/5/8, Make-up 8/15/25, Torquing 5/10/15, Pressure Test 45/60/90, Final Verification 5/7/12 min for Groups 1/2/3), with groups per tool/assembly as in that sheet.

**Values still to confirm** (also listed in the Run page and marked in the Library):

- Adjustable union assembly is not in the register for Pressure Test; it is set to **Group 1** so it is tested.
- Component lists for most assemblies are assumptions. Only the GLM and safety valve assemblies follow the deck/example.
- Safety valve function test (Additional Quality Check) is a **20-minute placeholder**.
- Make-up stands (4) and personnel (6, two per make-up) are placeholders; the deck says capacity is to be confirmed.
- Torquing uses one bucking machine only; Final Verification uses two members of the inspection pool.
- Pressure-test failure probability defaults to 0; replacement time (240 min) is a placeholder.
- The register has no assembly for the solid gauge mandrel and no tubing hanger; create them as custom assemblies/tools.

## API

`/api/config` (GET, PUT) · `/api/assumptions` · `/api/tools` (GET, POST, PUT/DELETE `{id}`) ·
`/api/assemblies` (GET, POST, PUT/DELETE `{id}`, POST `{id}/clone`, POST `{id}/reset`) ·
`/api/jobs` (GET, POST, PUT/DELETE `{job_id}`) · `/api/sample-job` ·
`/api/simulations` (POST with optional `start_datetime`, `seed`; GET) · `/api/simulations/{run_id}` · `/api/simulations/{run_id}/history.csv`

A job looks like:

```json
{"job_id": "J1", "well_name": "Ekulama", "load_out_date": "2026-12-10", "handover_date": "2026-12-08",
 "assemblies": [{"template_id": "safety_valve_assembly", "quantity": 2,
                 "material_arrival": "2026-11-26T10:00", "force_pressure_failures": 0}]}
```

See `examples/ekulama_sample_job.json`.

## Data storage

With PostgreSQL configured, master data and runs live in the database. In JSON mode, master data is stored as JSON in `data/` (created from `workshop_sim/seed.py` on first run) and runs in `runs/`. Each run stores a full snapshot of the configuration, tools, assemblies and jobs it used, so past results stay explainable. The engine does not depend on how data is stored.

## Limitations

- Predictions are only as good as the seed values above; **validate against controlled cases and real timings before relying on them operationally** (the proposal's validation gate).
- Pressure-test failures return to the pressure test only (no make-up rework). Replacement time is elapsed time, not working time. There is no manual "resolved after N hours" option for unresolved assemblies yet.
- Outsourced services are fixed elapsed delays (no provider availability or failed outsourced tests).
- People stay assigned to a task while it is paused for breaks or overnight (stands, bays and machines too). Releasing people at breaks is a modelling choice not yet offered.
- Concurrent editing by several users is not protected (last write wins).
- Personnel are headcount pools per activity, with no per-shift headcount, certification or absence modelling yet.
- Item arrival times apply to every copy of an assembly in a job line.
- Torquing is all-or-nothing per assembly; per-connection torque counts are not modelled.
- No authentication, role-based access or audit trail yet.
- Database writes are one transaction each, but two people editing the same record at once still means last write wins (no optimistic locking yet).
- Assembly `groups` entries for activities that are not in the route are not stored in PostgreSQL (they have no effect on a simulation).
- Simulation time in results is elapsed clock minutes from the start; work pauses overnight and at breaks.
