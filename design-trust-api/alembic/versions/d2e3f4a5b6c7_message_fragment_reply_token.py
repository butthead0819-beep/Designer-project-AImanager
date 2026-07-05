"""message_fragments.reply_token — reply-first delivery for merged fragments

Revision ID: d2e3f4a5b6c7
Revises: c1a2b3d4e5f6
Create Date: 2026-07-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd2e3f4a5b6c7'
down_revision: Union[str, None] = 'c1a2b3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('message_fragments', sa.Column('reply_token', sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column('message_fragments', 'reply_token')
