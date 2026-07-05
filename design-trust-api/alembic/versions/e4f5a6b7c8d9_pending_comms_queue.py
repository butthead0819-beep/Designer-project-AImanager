"""pending_comms: drop (line_user_id, kind) unique — allow FIFO queue per kind

Revision ID: e4f5a6b7c8d9
Revises: d2e3f4a5b6c7
Create Date: 2026-07-03
"""
from alembic import op

revision = "e4f5a6b7c8d9"
down_revision = "d2e3f4a5b6c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("uq_pending_comms_user_kind", "pending_comms", type_="unique")


def downgrade() -> None:
    # 降版前需自行確保每 (line_user_id, kind) 只剩一筆,否則唯一鍵建不回去
    op.create_unique_constraint(
        "uq_pending_comms_user_kind", "pending_comms", ["line_user_id", "kind"]
    )
