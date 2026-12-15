"""add_import_runs

Revision ID: i9k1m3o5q7s9
Revises: h8j0l2n4p6r8
Create Date: 2026-12-14 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'i9k1m3o5q7s9'
down_revision: Union[str, Sequence[str], None] = 'h8j0l2n4p6r8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'import_runs',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('ran_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('fetched', sa.Integer(), nullable=True),
        sa.Column('skipped', sa.Integer(), nullable=True),
        sa.Column('checked', sa.Integer(), nullable=True),
        sa.Column('created', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('updated', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('offline', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_import_runs_ran_at', 'import_runs', ['ran_at'])


def downgrade() -> None:
    op.drop_index('ix_import_runs_ran_at', table_name='import_runs')
    op.drop_table('import_runs')
