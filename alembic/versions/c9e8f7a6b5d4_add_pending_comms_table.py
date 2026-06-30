"""add pending_comms table

Revision ID: c9e8f7a6b5d4
Revises: ed3fd243d053
Create Date: 2026-06-30 09:47:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'c9e8f7a6b5d4'
down_revision: Union[str, None] = 'ed3fd243d053'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'pending_comms',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('line_user_id', sa.String(64), nullable=False),
        sa.Column('kind', sa.String(32), nullable=False),
        sa.Column('ref_id', sa.String(64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('line_user_id', 'kind', name='uq_pending_comms_user_kind'),
    )
    op.create_index('ix_pending_comms_line_user_id', 'pending_comms', ['line_user_id'])


def downgrade() -> None:
    op.drop_index('ix_pending_comms_line_user_id', table_name='pending_comms')
    op.drop_table('pending_comms')
