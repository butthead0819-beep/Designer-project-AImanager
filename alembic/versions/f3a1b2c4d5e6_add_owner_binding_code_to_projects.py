"""add owner_binding_code to projects

Revision ID: f3a1b2c4d5e6
Revises: c9e8f7a6b5d4
Create Date: 2026-07-02 07:28:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'f3a1b2c4d5e6'
down_revision: Union[str, None] = 'c9e8f7a6b5d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('projects', sa.Column('owner_binding_code', sa.String(length=12), nullable=True))
    op.create_index('ix_projects_owner_binding_code', 'projects', ['owner_binding_code'])


def downgrade() -> None:
    op.drop_index('ix_projects_owner_binding_code', table_name='projects')
    op.drop_column('projects', 'owner_binding_code')
