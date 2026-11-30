"""Storage interface shared by the JSON and PostgreSQL backends.

Every method deals in the same plain dicts/lists the simulation engine and the
API already use, so neither the engine nor the frontend knows (or cares) which
backend is active.

Backend choice (see ``get_storage``):
  STORAGE_BACKEND=json|postgres   explicit choice
  otherwise: PostgreSQL when DATABASE_URL is configured (env var or .env),
             the original JSON files in data/ and runs/ when it is not.
"""
import os

from workshop_sim import seed


class StorageError(Exception):
    """The storage backend could not complete the request."""


class InvalidData(StorageError):
    """A value does not fit the database (too long, wrong format)."""


class NotFound(StorageError):
    pass


class Conflict(StorageError):
    """The change would break a reference (e.g. deleting a tool an assembly uses)."""


def normalize_config(cfg):
    """Give configurations saved by older versions the newer settings."""
    cfg.setdefault("mandatory_activities", list(seed.default_config()["mandatory_activities"]))
    cfg.setdefault("pressure_test_failure", {}).setdefault("replacement_uses_working_time", False)
    return cfg


class Storage:
    backend = "abstract"

    # ---- whole data set (validation, simulation) ----
    def load_scenario(self):
        return {"config": self.get_config(), "tools": self.get_tools(),
                "assemblies": self.get_assemblies(), "jobs": self.get_jobs()}

    def ensure_seeded(self):
        """Make sure the default configuration, tools and assemblies exist."""

    # ---- configuration ----
    def get_config(self):
        raise NotImplementedError

    def save_config(self, config):
        raise NotImplementedError

    # ---- tools: list of dicts ----
    def get_tools(self):
        raise NotImplementedError

    def upsert_tool(self, tool):
        raise NotImplementedError

    def delete_tool(self, tool_id):
        raise NotImplementedError

    # ---- assemblies: dict of id -> template ----
    def get_assemblies(self):
        raise NotImplementedError

    def upsert_assembly(self, template):
        raise NotImplementedError

    def delete_assembly(self, template_id):
        raise NotImplementedError

    # ---- jobs: list of dicts ----
    def get_jobs(self):
        raise NotImplementedError

    def upsert_job(self, job):
        raise NotImplementedError

    def delete_job(self, job_id):
        raise NotImplementedError

    # ---- simulation runs ----
    def save_run(self, result):
        raise NotImplementedError

    def list_runs(self):
        raise NotImplementedError

    def get_run(self, run_id):
        raise NotImplementedError


def run_summary(result):
    """The few fields the run list needs."""
    return {
        "run_id": result.get("run_id"), "created_at": result.get("created_at"),
        "job_count": result.get("job_count"), "assembly_count": result.get("assembly_count"),
        "overall_workshop_completion": result.get("overall_workshop_completion"),
        "all_jobs_ready": result.get("all_jobs_ready", True),
    }


_instance = None


def get_storage():
    """The process-wide storage backend (created on first use)."""
    global _instance
    if _instance is not None:
        return _instance
    backend = os.environ.get("STORAGE_BACKEND", "").strip().lower()
    if not backend:
        try:
            from database.connection import configured_url
            backend = "postgres" if configured_url() else "json"
        except ImportError:
            backend = "json"
    if backend == "postgres":
        try:
            from database.repositories import SqlStorage
        except ImportError as exc:
            raise StorageError(
                "PostgreSQL storage needs SQLAlchemy and Psycopg: pip install -r requirements.txt "
                f"({exc})")
        _instance = SqlStorage.from_environment()
    elif backend == "json":
        from json_storage import JsonStorage
        _instance = JsonStorage.default()
    else:
        raise StorageError(f"Unknown STORAGE_BACKEND '{backend}' (use 'json' or 'postgres').")
    return _instance
