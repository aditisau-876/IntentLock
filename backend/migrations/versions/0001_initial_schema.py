"""Create the IntentLock application schema.

Revision ID: 0001_initial
Revises:
"""
from alembic import op
from app.db import Base
from app import models  # noqa: F401

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # checkfirst makes this baseline safe for installations bootstrapped by the
    # previous AUTO_CREATE_SCHEMA implementation. Future revisions should use
    # explicit ALTER/CREATE operations for additive, reviewable changes.
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)
    if bind.dialect.name == "postgresql":
        for table in Base.metadata.sorted_tables:
            quoted = bind.dialect.identifier_preparer.quote(table.name)
            op.execute(f"ALTER TABLE public.{quoted} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    # Intentionally refuse destructive baseline downgrade on a populated app.
    raise RuntimeError("The initial IntentLock schema is a protected baseline; restore from a database backup instead.")
