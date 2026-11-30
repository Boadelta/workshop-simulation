"""PostgreSQL (SQLAlchemy) implementation of the Storage interface.

All real conversion logic lives in ``mapping.py`` (pure Python, unit-tested).
This module only moves the resulting rows in and out of the tables, one
transaction per operation. It also works on SQLite, which the tests use.
"""
import copy
import functools
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.exc import DataError, IntegrityError, SQLAlchemyError

from storage import Conflict, InvalidData, NotFound, Storage, StorageError, normalize_config
from workshop_sim import seed

from . import mapping
from .models import (AssemblyComponent, AssemblyRouteStep, AssemblyTemplate, Job, JobAssembly,
                     JobComponentArrival, SimulationAssemblyResult, SimulationJobResult, SimulationRun,
                     Tool, WorkshopConfig)


def row_dict(obj):
    """ORM object -> plain dict of its columns (attribute names equal column names)."""
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}


def _data_errors(fn):
    """Turn the database's "value too long / wrong format" error into a clear InvalidData."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except DataError as exc:
            raise InvalidData("A value is too long or in the wrong format for the database.") from exc
    return wrapper


def _next_position(session, model):
    return (session.scalar(select(func.max(model.position))) or 0) + 1


class SqlStorage(Storage):
    backend = "postgres"

    def __init__(self, session_factory):
        self.Session = session_factory      # a sqlalchemy.orm.sessionmaker
        self._seeded = False

    @classmethod
    def from_environment(cls):
        from .connection import get_sessionmaker
        return cls(get_sessionmaker())

    # ---- setup ----
    def _ready(self):
        if not self._seeded:
            self.ensure_seeded()

    def ensure_seeded(self):
        try:
            with self.Session() as s:
                seeded = s.get(WorkshopConfig, 1) is not None
        except SQLAlchemyError as exc:
            raise StorageError("Cannot read the database tables. Is PostgreSQL running and have the "
                               "migrations been applied (alembic upgrade head)? "
                               f"({type(exc).__name__})") from exc
        if not seeded:
            self._save_config(seed.default_config())
            for tool in seed.default_tools():
                self._upsert_tool(tool)
            for template in seed.default_assemblies().values():
                self._upsert_assembly(template)
        self._seeded = True

    # ---- whole data set (one consistent read) ----
    def load_scenario(self):
        self._ready()
        with self.Session() as s:
            return {"config": self._read_config(s), "tools": self._read_tools(s),
                    "assemblies": self._read_assemblies(s), "jobs": self._read_jobs(s)}

    # ---- configuration ----
    def _read_config(self, s):
        obj = s.get(WorkshopConfig, 1)
        return normalize_config(copy.deepcopy(obj.data)) if obj else seed.default_config()

    def get_config(self):
        self._ready()
        with self.Session() as s:
            return self._read_config(s)

    def _save_config(self, config):
        with self.Session.begin() as s:
            obj = s.get(WorkshopConfig, 1)
            now = datetime.now(timezone.utc)
            if obj is None:
                s.add(WorkshopConfig(id=1, version=1, data=config, updated_at=now))
            else:
                obj.data = config           # assign a new object so the change is detected
                obj.version = (obj.version or 0) + 1
                obj.updated_at = now

    @_data_errors
    def save_config(self, config):
        self._ready()
        self._save_config(config)

    # ---- tools ----
    def _read_tools(self, s):
        rows = s.scalars(select(Tool).order_by(Tool.position, Tool.id)).all()
        return [mapping.row_to_tool(row_dict(r)) for r in rows]

    def get_tools(self):
        self._ready()
        with self.Session() as s:
            return self._read_tools(s)

    def _upsert_tool(self, tool):
        with self.Session.begin() as s:
            obj = s.get(Tool, tool["id"])
            if obj is None:
                s.add(Tool(**mapping.tool_to_row(tool, _next_position(s, Tool))))
            else:
                for key, value in mapping.tool_to_row(tool, obj.position).items():
                    setattr(obj, key, value)

    @_data_errors
    def upsert_tool(self, tool):
        self._ready()
        self._upsert_tool(tool)

    def delete_tool(self, tool_id):
        self._ready()
        try:
            with self.Session.begin() as s:
                if s.execute(delete(Tool).where(Tool.id == tool_id)).rowcount == 0:
                    raise NotFound(f"Tool '{tool_id}' not found.")
        except IntegrityError as exc:
            raise Conflict("Tool is still used by an assembly.") from exc

    # ---- assemblies ----
    def _read_assemblies(self, s):
        templates = s.scalars(select(AssemblyTemplate).order_by(AssemblyTemplate.position, AssemblyTemplate.id)).all()
        components, steps = defaultdict(list), defaultdict(list)
        for c in s.scalars(select(AssemblyComponent)).all():
            components[c.template_id].append(row_dict(c))
        for st in s.scalars(select(AssemblyRouteStep)).all():
            steps[st.template_id].append(row_dict(st))
        return {t.id: mapping.rows_to_template(row_dict(t), components[t.id], steps[t.id]) for t in templates}

    def get_assemblies(self):
        self._ready()
        with self.Session() as s:
            return self._read_assemblies(s)

    def _upsert_assembly(self, template):
        with self.Session.begin() as s:
            obj = s.get(AssemblyTemplate, template["id"])
            if obj is None:
                row, components, steps = mapping.template_to_rows(template, _next_position(s, AssemblyTemplate))
                s.add(AssemblyTemplate(**row))
            else:
                row, components, steps = mapping.template_to_rows(template, obj.position)
                for key, value in row.items():
                    setattr(obj, key, value)
                s.execute(delete(AssemblyComponent).where(AssemblyComponent.template_id == template["id"]))
                s.execute(delete(AssemblyRouteStep).where(AssemblyRouteStep.template_id == template["id"]))
            s.flush()                        # the template row must exist before its children
            s.add_all([AssemblyComponent(template_id=template["id"], **c) for c in components])
            s.add_all([AssemblyRouteStep(template_id=template["id"], **st) for st in steps])

    @_data_errors
    def upsert_assembly(self, template):
        self._ready()
        try:
            self._upsert_assembly(template)
        except IntegrityError as exc:       # e.g. a component names a tool that does not exist
            raise Conflict("The assembly refers to something that does not exist.") from exc

    def delete_assembly(self, template_id):
        self._ready()
        try:
            with self.Session.begin() as s:
                if s.get(AssemblyTemplate, template_id) is None:
                    raise NotFound(f"Assembly '{template_id}' not found.")
                s.execute(delete(AssemblyComponent).where(AssemblyComponent.template_id == template_id))
                s.execute(delete(AssemblyRouteStep).where(AssemblyRouteStep.template_id == template_id))
                s.execute(delete(AssemblyTemplate).where(AssemblyTemplate.id == template_id))
        except IntegrityError as exc:       # a saved job still uses it (RESTRICT); the transaction rolled back
            raise Conflict("A saved job still uses this assembly.") from exc

    # ---- jobs ----
    def _read_jobs(self, s):
        jobs = s.scalars(select(Job).order_by(Job.position, Job.job_id)).all()
        lines = defaultdict(list)
        line_rows = s.scalars(select(JobAssembly).order_by(JobAssembly.job_id, JobAssembly.position)).all()
        arrivals = defaultdict(list)
        for a in s.scalars(select(JobComponentArrival)).all():
            arrivals[a.job_assembly_id].append(row_dict(a))
        for line in line_rows:
            lines[line.job_id].append((row_dict(line), arrivals[line.id]))
        return [mapping.rows_to_job(row_dict(j), lines[j.job_id]) for j in jobs]

    def get_jobs(self):
        self._ready()
        with self.Session() as s:
            return self._read_jobs(s)

    @staticmethod
    def _delete_job_children(s, job_id):
        line_ids = select(JobAssembly.id).where(JobAssembly.job_id == job_id)
        s.execute(delete(JobComponentArrival).where(JobComponentArrival.job_assembly_id.in_(line_ids)))
        s.execute(delete(JobAssembly).where(JobAssembly.job_id == job_id))

    @_data_errors
    def upsert_job(self, job):
        self._ready()
        try:
            with self.Session.begin() as s:
                obj = s.get(Job, job["job_id"])
                if obj is None:
                    row, lines = mapping.job_to_rows(job, _next_position(s, Job))
                    s.add(Job(**row))
                else:
                    row, lines = mapping.job_to_rows(job, obj.position)
                    for key, value in row.items():
                        setattr(obj, key, value)
                    self._delete_job_children(s, job["job_id"])
                s.flush()
                for line, arrivals in lines:
                    line_obj = JobAssembly(job_id=job["job_id"], **line)
                    s.add(line_obj)
                    s.flush()                # we need its generated id for the arrival rows
                    s.add_all([JobComponentArrival(job_assembly_id=line_obj.id, **a) for a in arrivals])
        except IntegrityError as exc:
            raise Conflict("The job refers to an assembly that does not exist.") from exc

    def delete_job(self, job_id):
        self._ready()
        with self.Session.begin() as s:
            if s.get(Job, job_id) is None:
                raise NotFound(f"Job '{job_id}' not found.")
            self._delete_job_children(s, job_id)
            s.execute(delete(Job).where(Job.job_id == job_id))

    # ---- simulation runs ----
    @_data_errors
    def save_run(self, result):
        self._ready()
        run, jobs, assemblies = mapping.run_to_rows(result)
        with self.Session.begin() as s:
            s.add(SimulationRun(**run))
            s.flush()
            s.add_all([SimulationJobResult(run_id=run["run_id"], **j) for j in jobs])
            s.add_all([SimulationAssemblyResult(run_id=run["run_id"], **a) for a in assemblies])

    def list_runs(self):
        self._ready()
        with self.Session() as s:
            rows = s.scalars(select(SimulationRun).order_by(SimulationRun.created_at.desc())).all()
            return [mapping.run_row_summary(row_dict(r)) for r in rows]

    def get_run(self, run_id):
        self._ready()
        with self.Session() as s:
            obj = s.get(SimulationRun, run_id)
            if obj is None:
                raise NotFound("Simulation run not found.")
            return copy.deepcopy(obj.result)
