"""add_search_indexes

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29 18:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0004'
down_revision: Union[str, None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    indexes = [idx['name'] for idx in insp.get_indexes('functions')]

    if 'ix_functions_file_path' not in indexes:
        op.create_index('ix_functions_file_path', 'functions', ['file_path'], unique=False)
    if 'ix_functions_status' not in indexes:
        op.create_index('ix_functions_status', 'functions', ['status'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_functions_status', table_name='functions')
    op.drop_index('ix_functions_file_path', table_name='functions')
