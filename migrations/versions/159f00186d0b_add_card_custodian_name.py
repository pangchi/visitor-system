"""add card custodian name

Revision ID: 159f00186d0b
Revises: db52e102376d
Create Date: 2026-12-03 09:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

from models import EncryptedString


# revision identifiers, used by Alembic.
revision = '159f00186d0b'
down_revision = 'db52e102376d'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('cards', schema=None) as batch_op:
        batch_op.add_column(sa.Column('custodian_name', sa.String(length=120), nullable=True))


def downgrade():
    with op.batch_alter_table('cards', schema=None) as batch_op:
        batch_op.drop_column('custodian_name')
