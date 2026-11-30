"""Populate the database.

    python -m database.seed_database                 # load the defaults if the database is empty
    python -m database.seed_database --import-json   # also import data/*.json and runs/*.json

Importing is safe to repeat: existing records are updated, existing runs skipped.
"""
import argparse
import json
from pathlib import Path

from workshop_sim import ensure_valid

ROOT = Path(__file__).resolve().parents[1]


def import_json(store, data_dir=ROOT / "data", runs_dir=ROOT / "runs"):
    """Copy data saved by the JSON backend into `store`. Returns a count per kind."""
    data_dir, runs_dir = Path(data_dir), Path(runs_dir)
    counts = {"tools": 0, "assemblies": 0, "jobs": 0, "runs": 0, "config": 0}

    def load(name):
        path = data_dir / f"{name}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    config, tools, assemblies, jobs = (load(n) for n in ("config", "tools", "assemblies", "jobs"))
    if config:
        store.save_config(config)
        counts["config"] = 1
    for tool in tools or []:                       # tools first: assemblies reference them
        store.upsert_tool(tool)
        counts["tools"] += 1
    for template in (assemblies or {}).values():   # then assemblies: jobs reference them
        store.upsert_assembly(template)
        counts["assemblies"] += 1
    for job in jobs or []:
        store.upsert_job(job)
        counts["jobs"] += 1
    existing = {r["run_id"] for r in store.list_runs()}
    for path in sorted(runs_dir.glob("*.json")) if runs_dir.exists() else []:
        result = json.loads(path.read_text(encoding="utf-8"))
        result.setdefault("run_id", path.stem)
        result.setdefault("created_at", "1970-01-01T00:00:00+00:00")
        if result["run_id"] not in existing:
            store.save_run(result)
            counts["runs"] += 1
    ensure_valid(store.load_scenario(), require_jobs=False)   # fail loudly if the import is inconsistent
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--import-json", action="store_true", help="import data/*.json and runs/*.json")
    args = parser.parse_args()
    from database.repositories import SqlStorage
    store = SqlStorage.from_environment()
    store.ensure_seeded()
    print("Defaults are in place.")
    if args.import_json:
        print("Imported:", import_json(store))


if __name__ == "__main__":
    main()
