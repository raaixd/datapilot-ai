"""Store the full analysis payload on analysis_results.

Adds `details_json`, which holds everything needed to rebuild an analysis
for the UI after the fact: the validated plan, result columns, follow-up
questions, clarification options, notes, data-quality warnings, timings and
the user-facing status message.

Revision ID: 7c1e4b2a9d10
Revises: 32939f1c331e
Create Date: 2026-12-15 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "7c1e4b2a9d10"
down_revision: str | Sequence[str] | None = "32939f1c331e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("analysis_results", schema=None) as batch_op:
        batch_op.add_column(sa.Column("details_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("analysis_results", schema=None) as batch_op:
        batch_op.drop_column("details_json")
