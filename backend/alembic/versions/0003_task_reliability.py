"""Atomic submission, admission, outbox, fenced leases and microsecond task clocks."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME

revision = "0003_task_reliability"
down_revision = "0002_add_users"
branch_labels = depends_on = None


def clock():
    return sa.DateTime(timezone=True).with_variant(DATETIME(fsp=6), "mysql")


def upgrade():
    # Nullable ownership keeps legacy records accessible to admins without inventing an owner.
    op.add_column("task_runs", sa.Column("owner_username", sa.String(64), nullable=True))
    op.add_column("task_runs", sa.Column("admission_reserved", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("task_runs", sa.Column("lease_token", sa.String(64), nullable=True))
    op.add_column("task_runs", sa.Column("lease_expires_at", clock(), nullable=True))
    op.add_column("task_runs", sa.Column("attempt_started_at", clock(), nullable=True))
    op.create_index("ix_task_owner_status", "task_runs", ["owner_username", "status"])
    op.create_index("ix_task_type_status", "task_runs", ["task_type", "status"])
    op.create_index("ix_task_status_lease", "task_runs", ["status", "lease_expires_at"])
    op.create_index("ix_task_created_id", "task_runs", ["created_at", "task_id"])
    op.create_table("task_submissions",
                    sa.Column("submission_id", sa.String(64), primary_key=True),
                    sa.Column("payload_hash", sa.String(64), nullable=False),
                    sa.Column("task_id", sa.String(64), nullable=True),
                    sa.Column("resource_id", sa.String(64), nullable=True),
                    sa.Column("created_at", clock(), nullable=False))
    op.create_table("task_admission_counters",
                    sa.Column("scope", sa.String(160), primary_key=True),
                    sa.Column("active", sa.Integer(), nullable=False))
    op.create_table("task_outbox",
                    sa.Column("task_id", sa.String(64), sa.ForeignKey("task_runs.task_id"), primary_key=True),
                    sa.Column("available_at", clock(), nullable=False),
                    sa.Column("claim_token", sa.String(64), nullable=True),
                    sa.Column("claim_expires_at", clock(), nullable=True),
                    sa.Column("published_at", clock(), nullable=True),
                    sa.Column("publish_count", sa.Integer(), nullable=False),
                    sa.Column("last_error", sa.String(255), nullable=True))
    op.create_index("ix_outbox_available", "task_outbox", ["available_at"])
    if op.get_bind().dialect.name == "mysql":
        for column in ("created_at", "queued_at", "started_at", "finished_at", "updated_at"):
            op.alter_column("task_runs", column, existing_type=sa.DateTime(), type_=DATETIME(fsp=6),
                            existing_nullable=column in {"queued_at", "started_at", "finished_at"})
        op.alter_column("task_events", "occurred_at", existing_type=sa.DateTime(), type_=DATETIME(fsp=6), existing_nullable=False)


def downgrade():
    op.drop_table("task_outbox")
    op.drop_table("task_submissions")
    op.drop_table("task_admission_counters")
    for index in ("ix_task_owner_status", "ix_task_type_status", "ix_task_status_lease", "ix_task_created_id"):
        op.drop_index(index, table_name="task_runs")
    for column in ("owner_username", "admission_reserved", "lease_token", "lease_expires_at", "attempt_started_at"):
        op.drop_column("task_runs", column)
