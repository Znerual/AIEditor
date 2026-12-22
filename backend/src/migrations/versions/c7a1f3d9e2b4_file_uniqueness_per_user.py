"""Make file contents unique per user instead of globally

Revision ID: c7a1f3d9e2b4
Revises: b51bf915f99f
Create Date: 2026-12-22

Safe to run on databases that db.create_all() already built with the new schema.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c7a1f3d9e2b4'
down_revision = 'b51bf915f99f'
branch_labels = None
depends_on = None


def _drop_unique(table, column):
    """Removes single column uniqueness, whatever the constraint or index is called."""
    inspector = sa.inspect(op.get_bind())
    for constraint in inspector.get_unique_constraints(table):
        if constraint['column_names'] == [column]:
            op.drop_constraint(constraint['name'], table, type_='unique')
    for index in sa.inspect(op.get_bind()).get_indexes(table):
        if index['unique'] and index['column_names'] == [column] and not index.get('duplicates_constraint'):
            op.drop_index(index['name'], table_name=table)


def _create_index(table, column):
    name = f'ix_{table}_{column}'
    if name not in {index['name'] for index in sa.inspect(op.get_bind()).get_indexes(table)}:
        op.create_index(name, table, [column])


def upgrade():
    for column in ('filepath', 'content_hash', 'text_content_hash'):
        _drop_unique('file_contents', column)
    _drop_unique('sequence_embeddings', 'sequence_hash')
    _create_index('file_contents', 'filepath')
    _create_index('sequence_embeddings', 'sequence_hash')

    existing = {c['name'] for c in sa.inspect(op.get_bind()).get_unique_constraints('file_contents')}
    for column in ('filepath', 'content_hash'):
        name = f'uq_file_contents_user_{column}'
        if name not in existing:
            op.create_unique_constraint(name, 'file_contents', ['user_id', column])


def downgrade():
    # Fails if users have since stored equal names or contents; remove those rows first
    op.drop_constraint('uq_file_contents_user_filepath', 'file_contents', type_='unique')
    op.drop_constraint('uq_file_contents_user_content_hash', 'file_contents', type_='unique')
    op.drop_index('ix_file_contents_filepath', table_name='file_contents')
    op.create_index('ix_file_contents_filepath', 'file_contents', ['filepath'], unique=True)
    op.drop_index('ix_sequence_embeddings_sequence_hash', table_name='sequence_embeddings')
    op.create_unique_constraint('file_contents_content_hash_key', 'file_contents', ['content_hash'])
    op.create_unique_constraint('file_contents_text_content_hash_key', 'file_contents', ['text_content_hash'])
    op.create_unique_constraint('sequence_embeddings_sequence_hash_key', 'sequence_embeddings', ['sequence_hash'])
