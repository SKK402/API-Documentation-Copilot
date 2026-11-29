"""add_staleness_flag_signatures

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29 00:05:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0003'
down_revision: Union[str, None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Use batch/check existence or plain add_column with if_not_exists logic
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = [c['name'] for c in insp.get_columns('staleness_flags')]
    
    if 'old_signature' not in cols:
        op.add_column('staleness_flags', sa.Column('old_signature', sa.Text(), nullable=True))
    if 'new_signature' not in cols:
        op.add_column('staleness_flags', sa.Column('new_signature', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('staleness_flags', 'new_signature')
    op.drop_column('staleness_flags', 'old_signature')
