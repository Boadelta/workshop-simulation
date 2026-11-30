"""initial schema (11 tables)

Revision ID: 0001_initial
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

JSONType = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade():
    op.create_table(
        "workshop_config",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("data", JSONType, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "tools",
        sa.Column("id", sa.String(100), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("inspection_group", sa.String(20), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("check_name", sa.String(200), nullable=True),
        sa.Column("check_minutes", sa.Float(), nullable=True),
        sa.Column("check_placeholder", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "assembly_templates",
        sa.Column("id", sa.String(100), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("standard", sa.Boolean(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("assumptions", JSONType, nullable=False),
    )
    op.create_table(
        "assembly_components",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("template_id", sa.String(100), sa.ForeignKey("assembly_templates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tool_id", sa.String(100), sa.ForeignKey("tools.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_index("ix_assembly_components_template", "assembly_components", ["template_id"])
    op.create_index("ix_assembly_components_tool", "assembly_components", ["tool_id"])
    op.create_table(
        "assembly_route_steps",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("template_id", sa.String(100), sa.ForeignKey("assembly_templates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("activity_key", sa.String(100), nullable=True),
        sa.Column("group_name", sa.String(20), nullable=True),
        sa.Column("external_name", sa.String(200), nullable=True),
        sa.Column("turnaround_minutes", sa.Float(), nullable=True),
    )
    op.create_index("ix_assembly_route_steps_template", "assembly_route_steps", ["template_id"])
    op.create_table(
        "jobs",
        sa.Column("job_id", sa.String(100), primary_key=True),
        sa.Column("well_name", sa.String(200), nullable=False),
        sa.Column("load_out_date", sa.String(40), nullable=True),
        sa.Column("handover_date", sa.String(40), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_table(
        "job_assemblies",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("job_id", sa.String(100), sa.ForeignKey("jobs.job_id", ondelete="CASCADE"), nullable=False),
        sa.Column("template_id", sa.String(100), sa.ForeignKey("assembly_templates.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("material_arrival", sa.String(40), nullable=True),
        sa.Column("force_pressure_failures", sa.Integer(), nullable=False),
    )
    op.create_index("ix_job_assemblies_job", "job_assemblies", ["job_id"])
    op.create_index("ix_job_assemblies_template", "job_assemblies", ["template_id"])
    op.create_table(
        "job_component_arrivals",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("job_assembly_id", sa.Integer(), sa.ForeignKey("job_assemblies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_key", sa.String(150), nullable=False),
        sa.Column("arrival", sa.String(40), nullable=False),
    )
    op.create_index("ix_job_component_arrivals_line", "job_component_arrivals", ["job_assembly_id"])
    op.create_table(
        "simulation_runs",
        sa.Column("run_id", sa.String(80), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("start_datetime", sa.String(40), nullable=True),
        sa.Column("engine_version", sa.String(20), nullable=True),
        sa.Column("job_count", sa.Integer(), nullable=True),
        sa.Column("assembly_count", sa.Integer(), nullable=True),
        sa.Column("all_jobs_ready", sa.Boolean(), nullable=False),
        sa.Column("overall_completion", sa.String(40), nullable=True),
        sa.Column("last_ready_completion", sa.String(40), nullable=True),
        sa.Column("result", JSONType, nullable=False),
    )
    op.create_index("ix_simulation_runs_created", "simulation_runs", ["created_at"])
    op.create_table(
        "simulation_job_results",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", sa.String(80), sa.ForeignKey("simulation_runs.run_id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.String(100), nullable=False),
        sa.Column("well_name", sa.String(200), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("completion", sa.String(40), nullable=True),
        sa.Column("handover_date", sa.String(40), nullable=True),
        sa.Column("load_out_date", sa.String(40), nullable=True),
        sa.Column("meets_handover", sa.Boolean(), nullable=True),
        sa.Column("days_late", sa.Integer(), nullable=True),
        sa.Column("days_before_load_out", sa.Integer(), nullable=True),
        sa.Column("unresolved_assemblies", JSONType, nullable=False),
    )
    op.create_index("ix_simulation_job_results_run", "simulation_job_results", ["run_id"])
    op.create_table(
        "simulation_assembly_results",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", sa.String(80), sa.ForeignKey("simulation_runs.run_id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.String(100), nullable=False),
        sa.Column("assembly", sa.String(200), nullable=False),
        sa.Column("template_id", sa.String(100), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("ready", sa.String(40), nullable=True),
        sa.Column("ready_minute", sa.Float(), nullable=True),
        sa.Column("items_inspected_minute", sa.Float(), nullable=True),
        sa.Column("pressure_test_attempts", sa.Integer(), nullable=False),
    )
    op.create_index("ix_simulation_assembly_results_run", "simulation_assembly_results", ["run_id"])


def downgrade():
    for table in ("simulation_assembly_results", "simulation_job_results", "simulation_runs",
                  "job_component_arrivals", "job_assemblies", "jobs", "assembly_route_steps",
                  "assembly_components", "assembly_templates", "tools", "workshop_config"):
        op.drop_table(table)
