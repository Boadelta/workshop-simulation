"""The 11 tables.

  workshop_config            one JSONB row: activities, groups, resources, calendar, failure rules
  tools                      tool register (+ optional additional quality check columns)
  assembly_templates         standard and custom assemblies
  assembly_components        tools and quantities in each template
  assembly_route_steps       ordered route per template (activities and outsourced steps)
  jobs / job_assemblies / job_component_arrivals
  simulation_runs            one row per run, full result + configuration snapshot as JSONB
  simulation_job_results / simulation_assembly_results   queryable per-job and per-assembly outcomes

Attribute names equal column names on purpose (repositories rely on it).
"""
from sqlalchemy import (JSON, Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import declarative_base

Base = declarative_base()
JSONType = JSON().with_variant(JSONB(), "postgresql")


class WorkshopConfig(Base):
    __tablename__ = "workshop_config"
    id = Column(Integer, primary_key=True)          # always 1: a single current configuration
    version = Column(Integer, nullable=False, default=1)
    data = Column(JSONType, nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=False)


class Tool(Base):
    __tablename__ = "tools"
    id = Column(String(100), primary_key=True)
    name = Column(String(200), nullable=False)
    inspection_group = Column(String(20), nullable=False)
    position = Column(Integer, nullable=False, default=0)
    check_name = Column(String(200), nullable=True)
    check_minutes = Column(Float, nullable=True)
    check_placeholder = Column(Boolean, nullable=False, default=False)


class AssemblyTemplate(Base):
    __tablename__ = "assembly_templates"
    id = Column(String(100), primary_key=True)
    name = Column(String(200), nullable=False)
    standard = Column(Boolean, nullable=False, default=False)
    position = Column(Integer, nullable=False, default=0)
    assumptions = Column(JSONType, nullable=False, default=list)


class AssemblyComponent(Base):
    __tablename__ = "assembly_components"
    id = Column(Integer, primary_key=True, autoincrement=True)
    template_id = Column(String(100), ForeignKey("assembly_templates.id", ondelete="CASCADE"), nullable=False)
    tool_id = Column(String(100), ForeignKey("tools.id", ondelete="RESTRICT"), nullable=False)
    quantity = Column(Integer, nullable=False)
    position = Column(Integer, nullable=False, default=0)
    __table_args__ = (Index("ix_assembly_components_template", "template_id"),
                      Index("ix_assembly_components_tool", "tool_id"))


class AssemblyRouteStep(Base):
    __tablename__ = "assembly_route_steps"
    id = Column(Integer, primary_key=True, autoincrement=True)
    template_id = Column(String(100), ForeignKey("assembly_templates.id", ondelete="CASCADE"), nullable=False)
    position = Column(Integer, nullable=False)
    kind = Column(String(20), nullable=False)           # 'activity' or 'external'
    activity_key = Column(String(100), nullable=True)
    group_name = Column(String(20), nullable=True)      # duration group for assembly-level activities
    external_name = Column(String(200), nullable=True)
    turnaround_minutes = Column(Float, nullable=True)
    __table_args__ = (Index("ix_assembly_route_steps_template", "template_id"),)


class Job(Base):
    __tablename__ = "jobs"
    job_id = Column(String(100), primary_key=True)
    well_name = Column(String(200), nullable=False)
    load_out_date = Column(String(40), nullable=True)   # kept exactly as entered (date or date-time)
    handover_date = Column(String(40), nullable=True)
    position = Column(Integer, nullable=False, default=0)


class JobAssembly(Base):
    __tablename__ = "job_assemblies"
    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(100), ForeignKey("jobs.job_id", ondelete="CASCADE"), nullable=False)
    template_id = Column(String(100), ForeignKey("assembly_templates.id", ondelete="RESTRICT"), nullable=False)
    position = Column(Integer, nullable=False, default=0)
    quantity = Column(Integer, nullable=False, default=1)
    material_arrival = Column(String(40), nullable=True)
    force_pressure_failures = Column(Integer, nullable=False, default=0)
    __table_args__ = (Index("ix_job_assemblies_job", "job_id"), Index("ix_job_assemblies_template", "template_id"))


class JobComponentArrival(Base):
    __tablename__ = "job_component_arrivals"
    id = Column(Integer, primary_key=True, autoincrement=True)
    job_assembly_id = Column(Integer, ForeignKey("job_assemblies.id", ondelete="CASCADE"), nullable=False)
    item_key = Column(String(150), nullable=False)      # "pup_joint#2" (one item) or "pup_joint" (every item of that tool)
    arrival = Column(String(40), nullable=False)
    __table_args__ = (Index("ix_job_component_arrivals_line", "job_assembly_id"),)


class SimulationRun(Base):
    __tablename__ = "simulation_runs"
    run_id = Column(String(80), primary_key=True)
    created_at = Column(DateTime(timezone=True), nullable=False)
    start_datetime = Column(String(40), nullable=True)
    engine_version = Column(String(20), nullable=True)
    job_count = Column(Integer, nullable=True)
    assembly_count = Column(Integer, nullable=True)
    all_jobs_ready = Column(Boolean, nullable=False, default=True)
    overall_completion = Column(String(40), nullable=True)
    last_ready_completion = Column(String(40), nullable=True)
    result = Column(JSONType, nullable=False)           # full engine output incl. configuration snapshot
    __table_args__ = (Index("ix_simulation_runs_created", "created_at"),)


class SimulationJobResult(Base):
    __tablename__ = "simulation_job_results"
    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(80), ForeignKey("simulation_runs.run_id", ondelete="CASCADE"), nullable=False)
    job_id = Column(String(100), nullable=False)        # not a foreign key: history outlives deleted jobs
    well_name = Column(String(200), nullable=True)
    status = Column(String(20), nullable=False)
    completion = Column(String(40), nullable=True)
    handover_date = Column(String(40), nullable=True)
    load_out_date = Column(String(40), nullable=True)
    meets_handover = Column(Boolean, nullable=True)
    days_late = Column(Integer, nullable=True)
    days_before_load_out = Column(Integer, nullable=True)
    unresolved_assemblies = Column(JSONType, nullable=False, default=list)
    __table_args__ = (Index("ix_simulation_job_results_run", "run_id"),)


class SimulationAssemblyResult(Base):
    __tablename__ = "simulation_assembly_results"
    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(80), ForeignKey("simulation_runs.run_id", ondelete="CASCADE"), nullable=False)
    job_id = Column(String(100), nullable=False)
    assembly = Column(String(200), nullable=False)
    template_id = Column(String(100), nullable=True)
    status = Column(String(20), nullable=False)
    ready = Column(String(40), nullable=True)
    ready_minute = Column(Float, nullable=True)
    items_inspected_minute = Column(Float, nullable=True)
    pressure_test_attempts = Column(Integer, nullable=False, default=0)
    __table_args__ = (Index("ix_simulation_assembly_results_run", "run_id"),)


