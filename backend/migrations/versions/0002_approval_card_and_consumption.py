"""Add approval card snapshot and local jti consumption marker.

Revision ID: 0002_approval_card
Revises: 0001_initial_schema
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_approval_card"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("approvals", sa.Column("card_json", sa.Text(), nullable=True))
    op.add_column(
        "approvals", sa.Column("jti_consumed_at", sa.String(length=40), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("approvals", "jti_consumed_at")
    op.drop_column("approvals", "card_json")
