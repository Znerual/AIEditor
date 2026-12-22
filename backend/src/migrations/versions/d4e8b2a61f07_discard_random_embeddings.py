"""Discard embeddings, which were random numbers

Revision ID: d4e8b2a61f07
Revises: c7a1f3d9e2b4
Create Date: 2026-12-22

Embeddings are created again from the stored texts when they are needed.
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'd4e8b2a61f07'
down_revision = 'c7a1f3d9e2b4'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("DELETE FROM sequence_embeddings")
    op.execute("DELETE FROM file_embeddings")
    op.execute("UPDATE documents SET embedding_valid = false")


def downgrade():
    pass
