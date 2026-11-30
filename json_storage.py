"""The original file-based storage (data/*.json and runs/*.json), kept as a
zero-setup backend and as the reference behaviour the SQL backend is tested against."""
import json
import os
import uuid
from pathlib import Path

from storage import Conflict, NotFound, Storage, normalize_config, run_summary
from workshop_sim import seed

ROOT = Path(__file__).resolve().parent
_DEFAULTS = {"config": seed.default_config, "tools": seed.default_tools,
             "assemblies": seed.default_assemblies, "jobs": list}


class JsonStorage(Storage):
    backend = "json"

    def __init__(self, data_dir, runs_dir):
        self.data_dir, self.runs_dir = Path(data_dir), Path(runs_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.runs_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def default(cls):
        return cls(ROOT / "data", ROOT / "runs")

    # ---- file helpers ----
    def _write(self, path, value):
        """Temporary file + atomic replace: a crash never leaves half-written JSON."""
        path = Path(path)
        tmp = path.with_name(path.name + f".{uuid.uuid4().hex[:8]}.tmp")
        tmp.write_text(json.dumps(value, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def _read(self, name):
        path = self.data_dir / f"{name}.json"
        if not path.exists():
            value = _DEFAULTS[name]()
            self._write(path, value)
            return value
        return json.loads(path.read_text(encoding="utf-8"))

    def ensure_seeded(self):
        for name in _DEFAULTS:
            self._read(name)

    # ---- configuration ----
    def get_config(self):
        return normalize_config(self._read("config"))

    def save_config(self, config):
        self._write(self.data_dir / "config.json", config)

    # ---- tools ----
    def get_tools(self):
        return self._read("tools")

    def upsert_tool(self, tool):
        tools = self._read("tools")
        if any(t["id"] == tool["id"] for t in tools):
            tools = [tool if t["id"] == tool["id"] else t for t in tools]
        else:
            tools.append(tool)
        self._write(self.data_dir / "tools.json", tools)

    def delete_tool(self, tool_id):
        tools = self._read("tools")
        remaining = [t for t in tools if t["id"] != tool_id]
        if len(remaining) == len(tools):
            raise NotFound(f"Tool '{tool_id}' not found.")
        users = [a["name"] for a in self._read("assemblies").values()
                 if any(c["tool_id"] == tool_id for c in a["components"])]
        if users:
            raise Conflict(f"Tool is used by: {', '.join(users)}.")
        self._write(self.data_dir / "tools.json", remaining)

    # ---- assemblies ----
    def get_assemblies(self):
        return self._read("assemblies")

    def upsert_assembly(self, template):
        assemblies = self._read("assemblies")
        assemblies[template["id"]] = template  # an existing key keeps its position
        self._write(self.data_dir / "assemblies.json", assemblies)

    def delete_assembly(self, template_id):
        assemblies = self._read("assemblies")
        if template_id not in assemblies:
            raise NotFound(f"Assembly '{template_id}' not found.")
        if any(ja["template_id"] == template_id for j in self._read("jobs") for ja in j["assemblies"]):
            raise Conflict("A saved job still uses this assembly.")
        del assemblies[template_id]
        self._write(self.data_dir / "assemblies.json", assemblies)

    # ---- jobs ----
    def get_jobs(self):
        return self._read("jobs")

    def upsert_job(self, job):
        jobs = self._read("jobs")
        if any(j["job_id"] == job["job_id"] for j in jobs):
            jobs = [job if j["job_id"] == job["job_id"] else j for j in jobs]
        else:
            jobs.append(job)
        self._write(self.data_dir / "jobs.json", jobs)

    def delete_job(self, job_id):
        jobs = self._read("jobs")
        remaining = [j for j in jobs if j["job_id"] != job_id]
        if len(remaining) == len(jobs):
            raise NotFound(f"Job '{job_id}' not found.")
        self._write(self.data_dir / "jobs.json", remaining)

    # ---- runs ----
    def save_run(self, result):
        self._write(self.runs_dir / f"{Path(result['run_id']).name}.json", result)

    def list_runs(self):
        items = []
        for path in sorted(self.runs_dir.glob("*.json"), reverse=True):
            data = json.loads(path.read_text(encoding="utf-8"))
            data.setdefault("run_id", path.stem)
            items.append(run_summary(data))
        return items

    def get_run(self, run_id):
        path = self.runs_dir / f"{Path(run_id).name}.json"
        if not path.exists():
            raise NotFound("Simulation run not found.")
        return json.loads(path.read_text(encoding="utf-8"))
