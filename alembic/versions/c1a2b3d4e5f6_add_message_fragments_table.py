"""add message_fragments table

Revision ID: c1a2b3d4e5f6
Revises: b2c3d4e5f6a7
Create Date: 2026-07-03 09:15:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'c1a2b3d4e5f6'
down_revision: Union[str, None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'message_fragments',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('line_user_id', sa.String(64), nullable=False),
        sa.Column('kind', sa.String(32), nullable=False),
        sa.Column('fragments', sa.Text(), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('line_user_id', name='uq_message_fragments_user'),
    )
    op.create_index('ix_message_fragments_line_user_id', 'message_fragments', ['line_user_id'])


def downgrade() -> None:
    op.drop_index('ix_message_fragments_line_user_id', table_name='message_fragments')
    op.drop_table('message_fragments')
